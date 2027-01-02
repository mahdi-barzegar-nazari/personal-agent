"""The third news item is the third button and the third link, and what the bot sent by itself is remembered."""
from core.assistant import TaskAssistant, item_asked
from core.reader import item_links, plain
from core.web import with_links
from tests.fakes import OWNER, ScriptedLLM, say
from tests.test_reader import Links, make
from tests.test_reminders import NOW
from tests.test_web import RESULT

RESULTS = [dict(RESULT, url="https://a.test/1"), dict(RESULT, url="https://b.test/2")]
ANSWER = "خلاصه [1][2]\n- خبر یک [1]\n- خبر دو [1]\n- امبر فینچ [2]\nکدوم رو باز کنم؟"


def test_items_are_numbered_and_each_keeps_its_own_link():
    out = with_links(ANSWER, RESULTS)
    assert "\n1. خبر یک\n" in out and "\n3. امبر فینچ\n" in out and out.startswith("خلاصه\n")
    assert item_links(out) == ["https://a.test/1", "https://a.test/1", "https://b.test/2"]
    links = Links()
    made, _ = make(links=links)
    reply = made.with_open_buttons(OWNER, out)
    assert [row[0][0] for row in reply[1].rows] == ["📖 1 · a.test", "📖 2 · a.test", "📖 3 · b.test"]
    assert "\x01" not in plain(reply) and "امبر فینچ" in plain(reply)


def test_asking_for_an_item_by_its_place():
    assert item_asked("سومی رو باز کن و راجب امبر فینچ بگو") == (3, "summary")
    assert item_asked("متن کامل دومی رو بیار") == (2, "read")
    assert item_asked("خبر 4 رو بخون") == (4, "read") and item_asked("دانلود لینک دوم") == (2, "download")
    for other in ("دومی رو حذف کن", "اولی رو انجام دادم", "ترم دوم شروع شد", "فصل سوم رو توضیح بده"):
        assert item_asked(other) is None, other


def test_the_third_one_opens_the_third_link_without_asking_the_model():
    links = Links()
    links.news_links = ["https://a.test/1", "https://a.test/1", "https://b.test/2"]
    made, _ = make([say("خلاصه‌ی صفحه")], links=links)
    helper = TaskAssistant(ScriptedLLM([]), links, max_output_tokens=10, today=lambda: NOW.date(),
                           now=lambda: NOW, reader=made)
    replies, memory = helper.handle(OWNER, "سومی رو باز کن", [])
    assert "b.test" in replies[0] and "https://b.test/2" in memory


def test_selftest_keeps_the_github_reader(monkeypatch):
    import app
    from services.github import GitHubReader
    from tests.test_bale import ENV

    for key, value in {**ENV, "GITHUB_TOKEN": "t", "GITHUB_REPOS": "a/b"}.items():
        monkeypatch.setenv(key, value)
    deps, problems = app._build_deps()
    responder = deps.respond.__self__
    assert problems == [] and isinstance(responder.selftest.reader, GitHubReader)
