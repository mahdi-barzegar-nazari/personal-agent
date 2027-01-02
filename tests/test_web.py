"""/web: Tavily client against a stub server, then the answer building and the command."""
import json

import pytest

from config import Settings
from core import chat
from services.telegram_format import render
from core.web import is_refusal, without_weak, domain_of, source_link, trusted_first, with_links, WIDENED, drop_stale_years, search_options, CUT, PER_SOURCE_CHARS, TRUNCATED, WebSearch
from services.tavily import SearchError, TavilyClient
from tests.fakes import FakeMemory, FakeUsage, ScriptedLLM, StubServer
from tests.test_chat import make
from utils.log import redact

RESULT = {"title": "Title  one", "url": "https://example.com/a", "content": "fact"}


class FakeSearch:
    def __init__(self, results=None, fail=None):
        self.results, self.fail, self.queries = [dict(RESULT)] if results is None else results, fail, []

    def search(self, query, **options):
        self.queries.append(query)
        self.options = options
        if self.fail:
            raise self.fail
        return self.results, []


def model(text="جواب [1]", finish="stop"):
    return {"content": text, "tool_calls": [], "model": "m", "tokens": 42, "finish_reason": finish}


def test_client_sends_one_basic_search_and_keeps_only_web_links():
    items = [RESULT, {"title": "bad", "url": "javascript:x", "content": "no"}]
    server = StubServer(lambda m, p, h, b: (200, json.dumps({"results": items}).encode()))
    try:
        found, failures = TavilyClient("k" * 20, base=server.url).search("سؤال")
        assert failures == []
        method, path, headers, body = server.requests[0]
        assert method == "POST" and path == "/search" and headers["Authorization"] == "Bearer " + "k" * 20
        assert json.loads(body) == {"query": "سؤال", "search_depth": "basic", "max_results": 5,
                                    "include_published_date": True}
        assert found == [{"title": "Title one", "url": "https://example.com/a", "content": "fact", "published": ""}]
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
    llm = ScriptedLLM([model("q"), model()])
    out = WebSearch(FakeSearch(), llm, max_output_tokens=100).run("س")
    assert out.ok and out.answer == "جواب [1]"
    assert "\x01example.com\x02https://example.com/a\x01" in out.text and "توکن: 84" in out.text
    assert all(c["tools"] is None for c in llm.calls) and TRUNCATED not in out.text


def test_long_source_text_is_cut_with_a_mark_and_a_cut_answer_is_announced():
    llm = ScriptedLLM([model("q"), model(finish="length")])
    search = FakeSearch([dict(RESULT, content="x" * (PER_SOURCE_CHARS + 50))])
    out = WebSearch(search, llm, max_output_tokens=100).run("س")
    assert "x" * PER_SOURCE_CHARS + CUT in llm.calls[1]["messages"][1]["content"]
    assert TRUNCATED in out.text


def test_search_and_model_failures_are_reported():
    failed = WebSearch(FakeSearch(fail=SearchError("HTTP 432")), ScriptedLLM([model("q")]), max_output_tokens=10).run("س")
    assert not failed.ok and "HTTP 432" in failed.text
    empty = WebSearch(FakeSearch([]), ScriptedLLM([model("q")]), max_output_tokens=10).run("س")
    assert not empty.ok
    no_model = WebSearch(FakeSearch(), ScriptedLLM([model("q"), RuntimeError("HTTP 429")]), max_output_tokens=10).run("س")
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
    web = WebSearch(search, ScriptedLLM([model("python latest"), model()]), max_output_tokens=10)
    r, _, memory, usage = make(web=web)
    assert "https://example.com/a" in r.respond(7, "/web سؤال")
    assert memory.saved == [(7, "/web سؤال", "جواب [1]")] and usage.n == 1
    capped, _, _, _ = make(web=web, usage=FakeUsage(start=3), memory=FakeMemory())
    assert capped.respond(7, "/web x") == chat.LIMIT_REACHED.format(n=3) and search.queries == ["python latest"]


def test_a_bad_key_is_skipped_and_reported_by_position():
    def responder(method, path, headers, body):
        if headers["Authorization"].endswith("bad-key"):
            return 401, b"{}"
        return 200, json.dumps({"results": [RESULT]}).encode()

    server = StubServer(responder)
    try:
        client = TavilyClient(("bad-key", "good-key"), base=server.url)
        found, failures = client.search("x", start=0)
        assert found and len(failures) == 1 and failures[0].startswith("کلید 1: HTTP 401")
        assert "bad-key" not in failures[0] and len(server.requests) == 2
        assert client.search("x", start=1)[1] == []
    finally:
        server.close()


def test_all_keys_failing_names_each_one_and_a_refused_request_is_not_retried():
    for status, calls, expected in ((432, 2, "کلید 2: HTTP 432"), (400, 1, "HTTP 400")):
        server = StubServer(lambda m, p, h, b, status=status: (status, b"{}"))
        try:
            with pytest.raises(SearchError) as info:
                TavilyClient(("k1", "k2"), base=server.url).search("x")
            assert expected in str(info.value) and len(server.requests) == calls
        finally:
            server.close()


def test_a_failed_key_is_shown_under_the_answer():
    class OneBad(FakeSearch):
        def search(self, query, **options):
            return self.results, ["کلید 2: HTTP 401"]

    out = WebSearch(OneBad(), ScriptedLLM([model("q"), model()]), max_output_tokens=10).run("س")
    assert out.ok and "کلید 2: HTTP 401" in out.text


def test_keys_are_optional_comma_separated_hidden_and_redacted():
    one, two = "tvly-dev-" + "a1" * 12, "tvly-dev-" + "b2" * 12
    settings = Settings.from_env({"TAVILY_API_KEY": f"{one}, {two}"})
    assert settings.tavily_keys == (one, two) and one not in repr(settings)
    assert Settings.from_env({"TAVILY_API_KEYS": two, "TAVILY_API_KEY": one}).tavily_keys == (two, one)
    assert Settings.from_env({}).tavily_keys == () and not any("TAVILY" in p for p in settings.problems())
    assert one not in redact(f"failed with {one}")


def test_the_question_is_searched_as_is_when_wording_the_query_fails():
    for first in (RuntimeError("HTTP 429"), model(""), model("x" * 401), model("half", finish="length")):
        search = FakeSearch()
        out = WebSearch(search, ScriptedLLM([first, model()]), max_output_tokens=10).run("سؤال من")
        assert out.ok and search.queries == ["سؤال من"]


def test_current_questions_get_date_filters_and_lose_the_models_stale_year():
    assert search_options("آخرین مصاحبه‌ی ترامپ چیه؟") == {"topic": "news", "time_range": "week"}
    assert search_options("آخرین نسخه‌ی پایتون") == {"time_range": "month"}
    assert search_options("قضیه‌ی فیثاغورس") == {}
    assert drop_stale_years("Trump latest interview 2024", "آخرین مصاحبه", 2026) == "Trump latest interview"
    assert drop_stale_years("olympics 2024 news", "خبر المپیک ۲۰۲۴", 2026) == "olympics 2024 news"


def test_an_empty_filtered_search_is_widened_and_announced():
    class OnlyUnfiltered(FakeSearch):
        def search(self, query, **options):
            self.queries.append(query)
            return ([] if options else [dict(RESULT, published="Tue, 08 Dec 2026 10:00:00 GMT")]), []

    search = OnlyUnfiltered()
    out = WebSearch(search, ScriptedLLM([model("q"), model()]), max_output_tokens=10).run("آخرین خبر")
    assert len(search.queries) == 2 and WIDENED in out.text and "2 جستجوی Tavily" in out.text
    assert "example.com · 17 آذر" in out.text


def test_links_sit_under_the_item_that_cites_them_and_uncited_sources_are_hidden():
    results = [dict(RESULT, url=f"https://www.site{n}.com/x") for n in (1, 2, 3)]
    out = with_links("خلاصه\n- خبر اول [2]\n- خبر دوم【1†L3】\nمنابع: [1]، [2]", results)
    lines = out.split("\n")
    assert lines[1] == "1. خبر اول" and "site2.com" in lines[2] and "site1.com" in lines[4]
    assert "site3.com" not in out and "منابع:" not in out
    assert "site3.com" in with_links("بدون شماره", results)


def test_code_links_become_html_and_a_model_cannot_forge_one():
    link = source_link(dict(RESULT, url='https://example.com/a?q="x"'))
    html = render(link, True)
    assert '<a href="https://example.com/a?q=%22x%22">example.com</a>' in html
    assert "example.com: https://" in render(link, False)
    assert "<a " not in render(with_links("\x01bank\x02https://evil.test\x01 [1]", [dict(RESULT)]).split("\n")[0], True)


def test_news_asks_for_more_and_puts_agencies_first():
    items = [dict(RESULT, url="https://aggregator.test/a"), dict(RESULT, url="https://www.reuters.com/b")]
    assert [domain_of(i["url"]) for i in trusted_first(items)] == ["reuters.com", "aggregator.test"]
    search, llm = FakeSearch(items), ScriptedLLM([model("ai news"), model("- x [1]")])
    out = WebSearch(search, llm, max_output_tokens=10).run("چه خبر از هوش مصنوعی")
    assert search.options == {"topic": "news", "time_range": "week", "max_results": 10}
    assert "reuters.com" in out.text and "کدوم رو بیشتر باز کنم" in llm.calls[1]["messages"][0]["content"]


def test_social_and_video_sites_are_not_used_for_news():
    items = [dict(RESULT, url="https://www.youtube.com/watch?v=1"), dict(RESULT, url="https://uk.linkedin.com/p"),
             dict(RESULT, url="https://news.test/a")]
    out = WebSearch(FakeSearch(items), ScriptedLLM([model("q"), model("- x [1]")]), max_output_tokens=10).run("اخبار فناوری")
    assert "news.test" in out.text and "youtube" not in out.text and "linkedin" not in out.text


def test_current_affairs_are_searched_as_news_but_history_is_not():
    for text in ("قضیه گسترش نظامی کره جنوبی چیه", "کد های دو مدل جمنای سرقت شده؟", "جدیدا دو مدل رو هک کردن؟"):
        assert search_options(text) == {"topic": "news", "time_range": "week"}, text
    assert search_options("کوبا و آمریکا چه دشمنی تاریخی دارن؟") == {} and search_options("قضیه حد چیه") == {}
    assert without_weak([dict(RESULT, url="https://thevergetoday.pages.dev/x")]) == []


def test_a_refusal_is_answered_by_the_backup_model():
    llm = ScriptedLLM([model("q"), model("متأسفم، اما نمی‌توانم در این مورد کمکتان کنم.")])
    backup = ScriptedLLM([model("بله، گوگل گفت کدها کپی شده [1]")])
    out = WebSearch(FakeSearch(), llm, max_output_tokens=10, backup=backup).run("کدها سرقت شده؟")
    assert "گوگل گفت" in out.text and "متأسفم" not in out.text and "توکن: 126" in out.text
    assert not is_refusal("متأسفانه در نتایج اطلاعاتی نبود.")
