"""Groq chat client (OpenAI-compatible endpoint, stdlib only) with key rotation.

Keys are tried in rotation order. A rate limit, a bad key, a server error or a timeout moves on to the next
key; a rejected request (wrong model name, bad payload) stops at once because another key cannot fix it.
Errors only ever contain status codes and short server messages, never keys.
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


class LLMError(Exception):
    pass


class GroqClient:
    def __init__(self, keys, model: str, timeout: float = 20, deadline: float = 45, base_url: str = BASE_URL):
        self.keys = list(keys)
        self.model = model
        self.timeout = timeout
        self.deadline = deadline
        self.url = f"{base_url}/chat/completions"

    def chat(self, messages: list, max_tokens: int, start=None) -> str:
        if not self.keys:
            raise LLMError("no API keys configured")
        offset = random.randrange(len(self.keys)) if start is None else start % len(self.keys)
        order = self.keys[offset:] + self.keys[:offset]
        payload = json.dumps({
            "model": self.model, "messages": messages, "max_tokens": int(max_tokens), "temperature": 0.4,
        }).encode()
        began, failures = time.monotonic(), []
        for key in order:
            if failures and time.monotonic() - began > self.deadline:
                failures.append("deadline")
                break
            text, failure = self._attempt(key, payload)
            if text is not None:
                return text
            failures.append(failure)
        raise LLMError(f"all {len(order)} key(s) failed: {', '.join(failures)}")

    def _attempt(self, key: str, payload: bytes):
        """Returns (text, None) on success, or (None, short failure label) so the next key can be tried."""
        request = urllib.request.Request(self.url, data=payload, method="POST", headers={
            "Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = json.loads(response.read())
        except urllib.error.HTTPError as exc:
            try:
                detail = redact(exc.read(300).decode("utf-8", errors="replace").strip())
            except Exception:
                detail = ""
            if exc.code in (400, 404, 413, 422):
                raise LLMError(f"request rejected, HTTP {exc.code}: {detail}") from None
            return None, f"HTTP {exc.code}"
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            return None, type(exc).__name__
        try:
            text = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            return None, "unexpected answer"
        text = (text or "").strip()
        return (text, None) if text else (None, "empty reply")
