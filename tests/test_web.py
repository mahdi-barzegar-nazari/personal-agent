"""/web: Tavily client against a stub server, then the answer building and the command."""
import json

import pytest

from config import Settings
from core import chat
from core.web import CUT, PER_SOURCE_CHARS, TRUNCATED, WebSearch
from services.tavily import SearchError, TavilyClient
from tests.fakes import FakeMemory, FakeUsage, ScriptedLLM, StubServer
from tests.test_chat import make
from utils.log import redact

RESULT = {"title": "Title  one", "url": "https://example.com/a", "content": "fact"}


class FakeSearch:
    def __init__(self, results=None, fail=None):
        self.results, self.fail, self.queries = [dict(RESULT)] if results is None else results, fail, []

    def search(self, query):
        self.queries.append(query)
        if self.fail:
            raise self.fail
        return self.results


def model(text="جواب [1]", finish="stop"):
    return {"content": text, "tool_calls": [], "model": "m", "tokens": 42, "finish_reason": finish}


def test_client_sends_one_basic_search_and_keeps_only_web_links():
    items = [RESULT, {"title": "bad", "url": "javascript:x", "content": "no"}]
    server = StubServer(lambda m, p, h, b: (200, json.dumps({"results": items}).encode()))
    try:
        found = TavilyClient("k" * 20, base=server.url).search("سؤال")
        method, path, headers, body = server.requests[0]
        assert method == "POST" and path == "/search" and headers["Authorization"] == "Bearer " + "k" * 20
        assert json.loads(body) == {"query": "سؤال", "search_depth": "basic", "max_results": 5}
        assert found == [{"title": "Title one", "url": "https://example.com/a", "content": "fact"}]
    finally:
        server.close()


def test_client_errors_name_the_status_but_never_the_key():
    for status in (401, 429, 432, 500):
        server = StubServer(lambda m, p, h, b, status=status: (status, b"{}"))
        try:
            with pytest.raises(SearchError) as info:
                TavilyClient("secret-key-value", base=server.url).search("x")
            assert f"HTTP {status}" in str(info.value) and "secret-key-value" not in str(info.value)
        finally:
            server.close()


def test_answer_has_sources_written_by_code_and_no_tools():
    llm = ScriptedLLM([model()])
    out = WebSearch(FakeSearch(), llm, max_output_tokens=100).run("س")
    assert out.ok and out.answer == "جواب [1]"
    assert "[1] Title  one\nhttps://example.com/a" in out.text and "توکن: 42" in out.text
    assert llm.calls[0]["tools"] is None and TRUNCATED not in out.text


def test_long_source_text_is_cut_with_a_mark_and_a_cut_answer_is_announced():
    llm = ScriptedLLM([model(finish="length")])
    search = FakeSearch([dict(RESULT, content="x" * (PER_SOURCE_CHARS + 50))])
    out = WebSearch(search, llm, max_output_tokens=100).run("س")
    assert "x" * PER_SOURCE_CHARS + CUT in llm.calls[0]["messages"][1]["content"]
    assert TRUNCATED in out.text


def test_search_and_model_failures_are_reported():
    failed = WebSearch(FakeSearch(fail=SearchError("HTTP 432")), ScriptedLLM([]), max_output_tokens=10).run("س")
    assert not failed.ok and "HTTP 432" in failed.text
    empty = WebSearch(FakeSearch([]), ScriptedLLM([]), max_output_tokens=10).run("س")
    assert not empty.ok
    no_model = WebSearch(FakeSearch(), ScriptedLLM([RuntimeError("HTTP 429")]), max_output_tokens=10).run("س")
    assert not no_model.ok and "https://example.com/a" in no_model.text


def test_web_command_off_usage_and_too_long_do_not_count_or_search():
    off, _, _, usage = make()
    assert off.respond(1, "/web x") == chat.WEB_OFF and usage.n == 0
    search = FakeSearch()
    on, _, _, usage = make(web=WebSearch(search, ScriptedLLM([]), max_output_tokens=10))
    assert on.respond(1, "/web") == chat.WEB_USAGE
    assert "400" in on.respond(1, "/web " + "a" * 401)
    assert search.queries == [] and usage.n == 0


def test_web_command_counts_saves_and_obeys_the_daily_cap():
    search = FakeSearch()
    web = WebSearch(search, ScriptedLLM([model()]), max_output_tokens=10)
    r, _, memory, usage = make(web=web)
    assert "https://example.com/a" in r.respond(7, "/web سؤال")
    assert memory.saved == [(7, "/web سؤال", "جواب [1]")] and usage.n == 1
    capped, _, _, _ = make(web=web, usage=FakeUsage(start=3), memory=FakeMemory())
    assert capped.respond(7, "/web x") == chat.LIMIT_REACHED.format(n=3) and search.queries == ["سؤال"]


def test_the_key_is_optional_hidden_and_redacted():
    key = "tvly-dev-" + "a1" * 12
    settings = Settings.from_env({"TAVILY_API_KEY": key})
    assert settings.tavily_key == key and key not in repr(settings)
    assert Settings.from_env({}).tavily_key == "" and not any("TAVILY" in p for p in settings.problems())
    assert key not in redact(f"failed with {key}")
