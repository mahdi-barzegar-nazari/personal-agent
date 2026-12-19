"""Groq client against a local stub server (no real network)."""
import json

import pytest

from services.llm import USER_AGENT, GroqClient, LLMError
from tests.fakes import StubServer

OK = json.dumps({"choices": [{"message": {"content": "  سلام  "}}]}).encode()
MSGS = [{"role": "user", "content": "hi"}]


def _client(stub, keys=("key-a", "key-b"), **kw):
    return GroqClient(keys, "test-model", base_url=stub.url + "/openai/v1", **kw)


def test_success_sends_expected_request_and_strips_text():
    stub = StubServer(lambda m, p, h, b: (200, OK))
    try:
        assert _client(stub).chat(MSGS, 123, start=0) == "سلام"
        method, path, headers, body = stub.requests[0]
        lowered = {k.lower(): v for k, v in headers.items()}
        assert method == "POST" and path == "/openai/v1/chat/completions"
        assert lowered["authorization"] == "Bearer key-a" and lowered["user-agent"] == USER_AGENT
        sent = json.loads(body)
        assert sent["model"] == "test-model" and sent["max_tokens"] == 123 and sent["messages"] == MSGS
    finally:
        stub.close()


def test_rate_limit_rotates_to_the_next_key():
    def responder(m, p, h, b):
        key = {k.lower(): v for k, v in h.items()}["authorization"]
        return (429, b"{}") if key.endswith("key-a") else (200, OK)
    stub = StubServer(responder)
    try:
        assert _client(stub).chat(MSGS, 50, start=0) == "سلام"
        assert len(stub.requests) == 2
    finally:
        stub.close()


def test_start_offset_rotates_the_first_key():
    stub = StubServer(lambda m, p, h, b: (200, OK))
    try:
        _client(stub).chat(MSGS, 50, start=1)
        assert {k.lower(): v for k, v in stub.requests[0][2].items()}["authorization"] == "Bearer key-b"
    finally:
        stub.close()


def test_all_keys_failing_raises_with_codes_but_no_keys():
    stub = StubServer(lambda m, p, h, b: (401, b'{"error":"bad key"}'))
    try:
        with pytest.raises(LLMError) as exc:
            _client(stub, keys=("gsk_SECRETKEYONE12345678", "gsk_SECRETKEYTWO12345678")).chat(MSGS, 50, start=0)
        text = str(exc.value)
        assert "401" in text and "2 key" in text and "SECRETKEY" not in text
    finally:
        stub.close()


def test_rejected_request_stops_immediately():
    stub = StubServer(lambda m, p, h, b: (400, b'{"error":{"message":"model not found"}}'))
    try:
        with pytest.raises(LLMError) as exc:
            _client(stub).chat(MSGS, 50, start=0)
        assert "400" in str(exc.value) and "model not found" in str(exc.value)
        assert len(stub.requests) == 1
    finally:
        stub.close()


def test_empty_or_odd_answers_move_on_then_fail():
    stub = StubServer(lambda m, p, h, b: (200, b'{"choices":[{"message":{"content":"   "}}]}'))
    try:
        with pytest.raises(LLMError) as exc:
            _client(stub).chat(MSGS, 50, start=0)
        assert "empty reply" in str(exc.value)
    finally:
        stub.close()


def test_unreachable_server_is_an_llmerror():
    client = GroqClient(("k",), "m", timeout=1, base_url="http://127.0.0.1:9/openai/v1")
    with pytest.raises(LLMError):
        client.chat(MSGS, 50, start=0)


def test_no_keys_is_an_error():
    with pytest.raises(LLMError):
        GroqClient((), "m").chat(MSGS, 50)
