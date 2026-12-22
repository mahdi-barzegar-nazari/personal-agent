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


def _model_of(body):
    return json.loads(body)["model"]


def test_retired_model_falls_back_to_the_next_model():
    def responder(m, p, h, b):
        if _model_of(b) == "old-model":
            return 404, b'{"error":{"message":"The model `old-model` does not exist","code":"model_not_found"}}'
        return 200, OK
    stub = StubServer(responder)
    try:
        client = GroqClient(("k",), ["old-model", "new-model"], base_url=stub.url + "/openai/v1")
        assert client.chat(MSGS, 50, start=0) == "سلام"
        assert [_model_of(r[3]) for r in stub.requests] == ["old-model", "new-model"]
    finally:
        stub.close()


def test_rate_limited_model_falls_back_to_the_next_model():
    stub = StubServer(lambda m, p, h, b: (429, b"{}") if _model_of(b) == "big" else (200, OK))
    try:
        client = GroqClient(("k1", "k2"), ["big", "small"], base_url=stub.url + "/openai/v1")
        assert client.chat(MSGS, 50, start=0) == "سلام"
        assert [_model_of(r[3]) for r in stub.requests] == ["big", "big", "small"]
    finally:
        stub.close()


def test_every_model_failing_reports_each_model_without_keys():
    stub = StubServer(lambda m, p, h, b: (404, b'{"error":{"message":"model_not_found"}}'))
    try:
        client = GroqClient(("gsk_SECRETSECRETSECRET1",), ["m1", "m2"], base_url=stub.url + "/openai/v1")
        with pytest.raises(LLMError) as exc:
            client.chat(MSGS, 50, start=0)
        text = str(exc.value)
        assert "m1" in text and "m2" in text and "model_not_found" in text and "SECRETSECRET" not in text
    finally:
        stub.close()


def test_empty_answer_because_of_token_budget_is_labelled():
    stub = StubServer(lambda m, p, h, b: (200, b'{"choices":[{"message":{"content":""},"finish_reason":"length"}]}'))
    try:
        with pytest.raises(LLMError) as exc:
            _client(stub).chat(MSGS, 50, start=0)
        assert "ran out of tokens" in str(exc.value)
    finally:
        stub.close()


def test_list_models_filters_non_chat_models_and_rotates_keys():
    body = json.dumps({"data": [{"id": "whisper-large-v3"}, {"id": "openai/gpt-oss-120b"},
                                {"id": "playai-tts"}, {"id": "openai/gpt-oss-safeguard-20b"},
                                {"id": "qwen/qwen3.6-27b"}]}).encode()

    def responder(m, p, h, b):
        key = {k.lower(): v for k, v in h.items()}["authorization"]
        return (401, b"{}") if key.endswith("key-a") else (200, body)
    stub = StubServer(responder)
    try:
        assert _client(stub).list_models() == ["openai/gpt-oss-120b", "qwen/qwen3.6-27b"]
        assert all(r[1] == "/openai/v1/models" and r[0] == "GET" for r in stub.requests)
    finally:
        stub.close()
    bad = StubServer(lambda m, p, h, b: (401, b"{}"))
    try:
        with pytest.raises(LLMError):
            _client(bad).list_models()
    finally:
        bad.close()


TOOLS = [{"type": "function", "function": {"name": "list_files", "parameters": {"type": "object", "properties": {}}}}]


def test_tool_calls_are_returned_when_tools_are_offered_and_sent_in_the_request():
    reply = {"choices": [{"message": {"content": None, "tool_calls": [
        {"id": "call_1", "type": "function", "function": {"name": "list_files", "arguments": "{\"prefix\": \"core/\"}"}}]}}]}
    stub = StubServer(lambda m, p, h, b: (200, json.dumps(reply).encode()))
    try:
        message = _client(stub).chat_message(MSGS, 50, tools=TOOLS, start=0)
        assert message["content"] == "" and message["tool_calls"][0]["id"] == "call_1"
        assert message["tool_calls"][0]["function"] == {"name": "list_files", "arguments": "{\"prefix\": \"core/\"}"}
        sent = json.loads(stub.requests[0][3])
        assert sent["tools"] == TOOLS and sent["tool_choice"] == "auto"
    finally:
        stub.close()


def test_tool_calls_are_ignored_when_no_tools_were_offered():
    reply = {"choices": [{"message": {"content": "", "tool_calls": [
        {"id": "x", "type": "function", "function": {"name": "t", "arguments": "{}"}}]}}]}
    stub = StubServer(lambda m, p, h, b: (200, json.dumps(reply).encode()))
    try:
        with pytest.raises(LLMError) as exc:
            _client(stub).chat(MSGS, 50, start=0)
        assert "empty reply" in str(exc.value)
        assert "tools" not in json.loads(stub.requests[0][3])
    finally:
        stub.close()


def test_malformed_tool_calls_count_as_a_failed_attempt_and_missing_arguments_default_to_empty():
    bad = {"choices": [{"message": {"content": "", "tool_calls": [{"id": 5, "function": {"name": "x"}}]}}]}
    stub = StubServer(lambda m, p, h, b: (200, json.dumps(bad).encode()))
    try:
        with pytest.raises(LLMError):
            _client(stub).chat_message(MSGS, 50, tools=TOOLS, start=0)
    finally:
        stub.close()
    ok = {"choices": [{"message": {"content": "", "tool_calls": [
        {"id": "a", "type": "function", "function": {"name": "list_files"}}]}}]}
    stub = StubServer(lambda m, p, h, b: (200, json.dumps(ok).encode()))
    try:
        assert _client(stub).chat_message(MSGS, 50, tools=TOOLS, start=0)["tool_calls"][0]["function"]["arguments"] == "{}"
    finally:
        stub.close()


def test_tool_use_failed_on_one_model_falls_back_to_the_next():
    def responder(m, p, h, b):
        if json.loads(b)["model"] == "flaky":
            return 400, b'{"error":{"message":"Failed to call a function","code":"tool_use_failed"}}'
        return 200, json.dumps({"choices": [{"message": {"content": "ok", "tool_calls": []}}]}).encode()
    stub = StubServer(responder)
    try:
        client = GroqClient(("k",), ["flaky", "steady"], base_url=stub.url + "/openai/v1")
        assert client.chat_message(MSGS, 50, tools=TOOLS, start=0)["content"] == "ok"
    finally:
        stub.close()


def test_check_keys_reports_each_key_by_number_and_returns_model_ids():
    body = json.dumps({"data": [{"id": "openai/gpt-oss-120b"}, {"id": "whisper-large-v3"}]}).encode()

    def responder(m, p, h, b):
        key = {k.lower(): v for k, v in h.items()}["authorization"]
        return (401, b"{}") if key.endswith("key-a") else (200, body)
    stub = StubServer(responder)
    try:
        results, ids = _client(stub).check_keys()
        assert results == [(1, False, "HTTP 401"), (2, True, "OK")]
        assert ids == ["openai/gpt-oss-120b", "whisper-large-v3"]  # unfiltered: the self-test needs every id
    finally:
        stub.close()
    results, ids = GroqClient(("k",), "m", timeout=1, base_url="http://127.0.0.1:9/openai/v1").check_keys()
    assert results[0][1] is False and ids == []


def test_thinking_blocks_are_removed_from_reasoning_model_answers():
    from services.llm import strip_thinking
    assert strip_thinking("<think>فکر می‌کنم...</think>\nجواب نهایی") == "جواب نهایی"
    assert strip_thinking("<THINK>a\nb</THINK>x<think>c</think>y") == "xy"
    assert strip_thinking("<think>ran out of tokens while thinking") == ""
    assert strip_thinking("متن عادی") == "متن عادی"
    reply = {"choices": [{"message": {"content": "<think>hmm</think>سلام"}}]}
    stub = StubServer(lambda m, p, h, b: (200, json.dumps(reply).encode()))
    try:
        assert _client(stub).chat(MSGS, 50, start=0) == "سلام"
    finally:
        stub.close()
    only_thinking = {"choices": [{"message": {"content": "<think>never finished"}, "finish_reason": "length"}]}
    stub = StubServer(lambda m, p, h, b: (200, json.dumps(only_thinking).encode()))
    try:
        with pytest.raises(LLMError) as exc:
            _client(stub).chat(MSGS, 50, start=0)
        assert "ran out of tokens" in str(exc.value)
    finally:
        stub.close()
