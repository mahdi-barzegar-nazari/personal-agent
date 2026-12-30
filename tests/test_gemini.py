"""Gemini writes web answers when its key is set; Groq takes over when it cannot."""
import json

import app
from core.web import WebSearch
from services import llm as llm_module
from services.llm import FirstOf, GroqClient, LLMError
from tests.fakes import ScriptedLLM, StubServer
from tests.test_bale import ENV
from tests.test_web import FakeSearch, model
from utils.log import redact


def test_gemini_is_called_like_openai_without_the_gpt_oss_setting():
    answer = {"choices": [{"message": {"content": "سلام"}, "finish_reason": "stop"}], "usage": {"total_tokens": 5}}
    server = StubServer(lambda m, p, h, b: (200, json.dumps(answer).encode()))
    try:
        client = GroqClient(("k1",), ("gemini-3.5-flash-lite",), base_url=server.url, reasoning_effort="low")
        assert client.chat_message([{"role": "user", "content": "x"}], 50)["content"] == "سلام"
        _, path, headers, body = server.requests[0]
        assert path == "/chat/completions" and headers["Authorization"] == "Bearer k1"
        assert "reasoning_effort" not in json.loads(body)
    finally:
        server.close()


def test_groq_takes_over_and_the_answer_says_so():
    class Broken:
        def chat_message(self, *args, **kwargs):
            raise LLMError("all 1 key(s) failed: HTTP 429 RPD")

    backup = ScriptedLLM([model("q"), model("جواب [1]")])
    out = WebSearch(FakeSearch(), FirstOf(Broken(), backup), max_output_tokens=10).run("س")
    assert out.ok and "Gemini: all 1 key(s) failed: HTTP 429 RPD" in out.text
    fine = ScriptedLLM([model("q"), model("جواب [1]")])
    out = WebSearch(FakeSearch(), FirstOf(fine, ScriptedLLM([])), max_output_tokens=10).run("س")
    assert "⚠️" not in out.text and "| m |" in out.text


def test_gemini_is_optional_and_only_the_web_uses_it(monkeypatch):
    for key, value in ENV.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("TAVILY_API_KEY", "t")
    monkeypatch.delenv("BALE_BOT_TOKEN", raising=False)
    for gemini_key, expected in (("", GroqClient), ("g1,g2", FirstOf)):
        monkeypatch.setenv("GEMINI_API_KEY", gemini_key)
        deps, problems = app._build_deps()
        responder = deps.respond.__self__
        assert problems == [] and isinstance(responder.web.llm, expected)
        assert isinstance(responder.assistant.llm, GroqClient)
    assert responder.web.llm.first.base_url == llm_module.GEMINI_BASE_URL
    key = "AIza" + "a1" * 18
    assert key not in redact(f"failed {key}")


def test_a_bad_gemini_key_moves_on_to_the_next_one():
    good = {"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]}

    def responder(method, path, headers, body):
        if headers["Authorization"].endswith("bad"):
            return 400, b'[{"error": {"message": "API key not valid. Please pass a valid API key."}}]'
        return 200, json.dumps(good).encode()

    server = StubServer(responder)
    try:
        client = GroqClient(("bad", "good"), ("m",), base_url=server.url)
        assert client.chat_message([], 10, start=0)["content"] == "ok" and len(server.requests) == 2
    finally:
        server.close()
