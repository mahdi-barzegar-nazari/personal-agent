"""Groq chat client (OpenAI-compatible endpoint, stdlib only) with key rotation and model fallback.

For each model, keys are tried in rotation order: a rate limit, a bad key, a server error or a timeout moves on to
the next key. If a model cannot answer at all (retired, no access, every key rate-limited for it) the next model in
the list is tried; limits are per model, so this also helps with quota. Errors only ever contain status codes and
short server messages, never keys.
"""
import json
import random
import time
import urllib.error
import urllib.request

from utils.log import redact

BASE_URL = "https://api.groq.com/openai/v1"
# Cloudflare in front of some APIs rejects the default "Python-urllib" agent, so we identify ourselves.
USER_AGENT = "personal-agent/0.3 (+https://github.com)"
NOT_CHAT = ("whisper", "tts", "guard", "orpheus", "embed", "safeguard")


class LLMError(Exception):
    pass


class GroqClient:
    def __init__(self, keys, models, timeout: float = 20, deadline: float = 50, base_url: str = BASE_URL):
        self.keys = list(keys)
        self.models = [models] if isinstance(models, str) else list(models)
        self.timeout = timeout
        self.deadline = deadline
        self.base_url = base_url
        self.url = f"{base_url}/chat/completions"

    def chat(self, messages: list, max_tokens: int, start=None) -> str:
        if not self.keys or not self.models:
            raise LLMError("no API keys or models configured")
        began, problems = time.monotonic(), []
        for model in self.models:
            if problems and time.monotonic() - began > self.deadline:
                problems.append("deadline")
                break
            try:
                return self._chat_with_model(model, messages, max_tokens, start, began)
            except LLMError as exc:
                problems.append(f"{model}: {exc}")
        raise LLMError(" | ".join(problems))

    def _chat_with_model(self, model, messages, max_tokens, start, began) -> str:
        offset = random.randrange(len(self.keys)) if start is None else start % len(self.keys)
        order = self.keys[offset:] + self.keys[:offset]
        payload = json.dumps({
            "model": model, "messages": messages, "max_tokens": int(max_tokens), "temperature": 0.4,
        }).encode()
        failures = []
        for key in order:
            if failures and time.monotonic() - began > self.deadline:
                failures.append("deadline")
                break
            text, failure = self._attempt(key, payload)
            if text is not None:
                return text
            failures.append(failure)
        raise LLMError(f"all {len(order)} key(s) failed: {', '.join(failures)}")

    def _headers(self, key: str) -> dict:
        return {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": USER_AGENT}

    def _attempt(self, key: str, payload: bytes):
        """Returns (text, None) on success, or (None, short failure label) so the next key can be tried."""
        request = urllib.request.Request(self.url, data=payload, method="POST", headers=self._headers(key))
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = json.loads(response.read())
        except urllib.error.HTTPError as exc:
            try:
                detail = redact(exc.read(300).decode("utf-8", errors="replace").strip())
            except Exception:
                detail = ""
            if exc.code in (400, 404, 413, 422):  # the request itself was refused; another key will not help
                raise LLMError(f"request rejected, HTTP {exc.code}: {detail}") from None
            return None, f"HTTP {exc.code}"
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            return None, type(exc).__name__
        try:
            choice = body["choices"][0]
            text = choice["message"]["content"]
        except (KeyError, IndexError, TypeError):
            return None, "unexpected answer"
        text = (text or "").strip()
        if text:
            return text, None
        # Reasoning models spend part of max_tokens on thinking; an empty answer usually means it ran out.
        return None, "empty reply (ran out of tokens)" if choice.get("finish_reason") == "length" else "empty reply"

    def list_models(self) -> list:
        """IDs of the chat models this account can use right now (whisper, tts, guard models are left out)."""
        last = "no keys"
        for key in self.keys:
            request = urllib.request.Request(f"{self.base_url}/models", headers=self._headers(key))
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    data = json.loads(response.read())["data"]
                ids = sorted(item["id"] for item in data if isinstance(item, dict) and isinstance(item.get("id"), str))
                return [i for i in ids if not any(word in i.lower() for word in NOT_CHAT)]
            except urllib.error.HTTPError as exc:
                last = f"HTTP {exc.code}"
            except (urllib.error.URLError, TimeoutError, ValueError, KeyError, TypeError) as exc:
                last = type(exc).__name__
        raise LLMError(f"could not list models ({last})")
