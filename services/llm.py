"""Groq chat client (OpenAI-compatible endpoint, stdlib only) with key rotation and model fallback.

For each model, keys are tried in rotation order: a rate limit, a bad key, a server error or a timeout moves on to
the next key. If a model cannot answer at all (retired, no access, every key rate-limited for it) the next model in
the list is tried; limits are per model, so this also helps with quota. Errors only ever contain status codes and
short server messages, never keys.
"""
import json
import random
import re
import time
import urllib.error
import urllib.request

from utils.log import redact

BASE_URL = "https://api.groq.com/openai/v1"
# Cloudflare in front of some APIs rejects the default "Python-urllib" agent, so we identify ourselves.
USER_AGENT = "personal-agent/0.3 (+https://github.com)"
NOT_CHAT = ("whisper", "tts", "guard", "orpheus", "embed", "safeguard")
_THINK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


def strip_thinking(text: str) -> str:
    """Some reasoning models put their thoughts in <think>...</think> inside the answer; those are not for the user.
    An unterminated <think> (the model ran out of tokens while thinking) leaves nothing usable after it."""
    text = _THINK.sub("", text)
    cut = re.search(r"<think>", text, re.IGNORECASE)
    return (text[:cut.start()] if cut else text).strip()


class LLMError(Exception):
    pass


class _Rejected(LLMError):
    """The request itself was refused (bad model name, too large, ...): another key will not help."""

    def __init__(self, code: int, detail: str):
        super().__init__(f"request rejected, HTTP {code}: {detail}")
        self.code, self.detail = code, detail


_LIMIT_KIND = re.compile(r"\((TPM|TPD|RPM|RPD)\)")


class GroqClient:
    def __init__(self, keys, models, timeout: float = 20, deadline: float = 50, base_url: str = BASE_URL,
                 reasoning_effort: str = "", max_wait: float = 8, sleep=time.sleep):
        self.reasoning_effort, self.max_wait, self.sleep = reasoning_effort, max_wait, sleep
        self.keys = list(keys)
        self.models = [models] if isinstance(models, str) else list(models)
        self.timeout = timeout
        self.deadline = deadline
        self.base_url = base_url
        self.url = f"{base_url}/chat/completions"

    def chat(self, messages: list, max_tokens: int, start=None) -> str:
        return self.chat_message(messages, max_tokens, start=start)["content"]

    def chat_message(self, messages: list, max_tokens: int, tools=None, start=None) -> dict:
        """One model turn. Returns {"content": str, "tool_calls": [...]}; tool_calls is empty unless `tools` was given
        and the model asked for tools (then content may be empty)."""
        if not self.keys or not self.models:
            raise LLMError("no API keys or models configured")
        began, problems = time.monotonic(), []
        for model in self.models:
            if problems and time.monotonic() - began > self.deadline:
                problems.append("deadline")
                break
            try:
                return self._chat_with_model(model, messages, max_tokens, tools, start, began)
            except LLMError as exc:
                problems.append(f"{model}: {exc}")
        raise LLMError(" | ".join(problems))

    def _extra_params(self, model: str) -> dict:
        # gpt-oss models always reason; a low effort leaves more of max_tokens for the actual answer.
        if self.reasoning_effort and model.startswith("openai/gpt-oss"):
            return {"reasoning_effort": self.reasoning_effort}
        return {}

    def _chat_with_model(self, model, messages, max_tokens, tools, start, began) -> dict:
        offset = random.randrange(len(self.keys)) if start is None else start % len(self.keys)
        order = self.keys[offset:] + self.keys[:offset]
        body = {"model": model, "messages": messages, "max_tokens": int(max_tokens), "temperature": 0.4}
        if tools:
            body["tools"], body["tool_choice"] = tools, "auto"
        extra = self._extra_params(model)
        try:
            return self._run_keys(model, dict(body, **extra), order, bool(tools), began)
        except _Rejected as exc:
            if extra and exc.code == 400 and "reasoning" in exc.detail.lower():
                return self._run_keys(model, body, order, bool(tools), began)  # that parameter was not accepted
            raise

    def _run_keys(self, model, body, order, expect_tools, began) -> dict:
        payload = json.dumps(body).encode()
        failures = []
        for key in order:
            elapsed = time.monotonic() - began
            if failures and elapsed > self.deadline:
                failures.append("deadline")
                break
            message, failure = self._attempt(key, payload, expect_tools, allow_wait=elapsed < self.deadline / 2)
            if message is not None:
                message["model"] = model
                return message
            failures.append(failure)
        raise LLMError(f"all {len(order)} key(s) failed: {', '.join(failures)}")

    def _headers(self, key: str) -> dict:
        return {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": USER_AGENT}

    def _attempt(self, key: str, payload: bytes, expect_tools: bool = False, allow_wait: bool = False,
                 _retried: bool = False):
        """Returns (message, None) on success, or (None, short failure label) so the next key can be tried."""
        request = urllib.request.Request(self.url, data=payload, method="POST", headers=self._headers(key))
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = json.loads(response.read())
        except urllib.error.HTTPError as exc:
            try:
                full = redact(exc.read(600).decode("utf-8", errors="replace").strip())
            except Exception:
                full = ""
            if exc.code == 400 and "api key" in full.lower():
                return None, "HTTP 400 (bad key)"  # Google's answer for a wrong key: the next key may work
            if exc.code in (400, 404, 413, 422):
                raise _Rejected(exc.code, full[:300]) from None
            if exc.code == 429:
                kind = _LIMIT_KIND.search(full)  # which limit: per minute (TPM/RPM) or per day (TPD/RPD)
                kind = kind.group(1) if kind else ""
                try:
                    wait = float(exc.headers.get("retry-after"))
                except (TypeError, ValueError, AttributeError):
                    wait = None
                if (allow_wait and not _retried and kind not in ("TPD", "RPD") and wait is not None
                        and 0 < wait <= self.max_wait):
                    self.sleep(wait)  # a per-minute limit usually clears within seconds
                    return self._attempt(key, payload, expect_tools, allow_wait, _retried=True)
                return None, "HTTP 429" + (f" {kind}" if kind else "")
            return None, f"HTTP {exc.code}"
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            return None, type(exc).__name__
        try:
            choice = body["choices"][0]
            raw = choice["message"]
            text = strip_thinking(raw.get("content") or "")
            calls = []
            for call in (raw.get("tool_calls") or []) if expect_tools else []:
                function = call["function"]
                if isinstance(call["id"], str) and isinstance(function["name"], str):
                    arguments = function.get("arguments")
                    calls.append({"id": call["id"], "type": "function", "function": {
                        "name": function["name"], "arguments": arguments if isinstance(arguments, str) else "{}"}})
        except (KeyError, IndexError, TypeError, AttributeError):
            return None, "unexpected answer"
        if text or calls:
            usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
            tokens = usage.get("total_tokens")
            return {"content": text, "tool_calls": calls, "finish_reason": choice.get("finish_reason"),
                    "tokens": tokens if isinstance(tokens, int) else 0}, None
        # Reasoning models spend part of max_tokens on thinking; an empty answer usually means it ran out.
        return None, "empty reply (ran out of tokens)" if choice.get("finish_reason") == "length" else "empty reply"

    def check_keys(self):
        """Tries every key on GET /models. Returns ([(number, ok, label)], all_model_ids). Never returns keys."""
        results, ids = [], []
        for number, key in enumerate(self.keys, 1):
            request = urllib.request.Request(f"{self.base_url}/models", headers=self._headers(key))
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    data = json.loads(response.read())["data"]
                results.append((number, True, "OK"))
                ids = ids or sorted(i["id"] for i in data if isinstance(i, dict) and isinstance(i.get("id"), str))
            except urllib.error.HTTPError as exc:
                results.append((number, False, f"HTTP {exc.code}"))
            except (urllib.error.URLError, TimeoutError, ValueError, KeyError, TypeError) as exc:
                results.append((number, False, type(exc).__name__))
        return results, ids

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


GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"  # Google's OpenAI-compatible endpoint


class FirstOf:
    """Asks the first client; if it cannot answer at all, the second one. The message says when that happened."""

    def __init__(self, first, second, first_name: str = "Gemini"):
        self.first, self.second, self.first_name = first, second, first_name

    def chat_message(self, messages: list, max_tokens: int, tools=None, start=None) -> dict:
        try:
            return self.first.chat_message(messages, max_tokens, tools=tools, start=start)
        except LLMError as exc:
            message = self.second.chat_message(messages, max_tokens, tools=tools, start=start)
            return dict(message, fallback=f"{self.first_name}: {str(exc)[:160]}")
