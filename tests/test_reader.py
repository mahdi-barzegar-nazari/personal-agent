"""Opening links: only public addresses, nothing lost when cut into parts, and buttons that work from the bot."""
import json
import socket
from datetime import datetime

import pytest

from core import page, reader, webhook
from core.assistant import TaskAssistant
from core.outgoing import Outgoing, Send
from services import fetch, telegram_api
from services.supabase_rest import RestClient
from services.tasks import TaskStore
from services.tavily import TavilyClient
from services.telegram_format import LINK
from tests.fakes import OWNER, SECRET, FakeStore, ScriptedLLM, StubServer, ask, say, tool_call
from tests.test_reminders import NOW, TimerTasks

PARAGRAPH = "This is a sentence of the article. " * 40


class Links(TimerTasks):
    def __init__(self):
        super().__init__()
        self.saved, self.news_links = {}, []

    def save_links(self, chat_id, urls, kind="news"):
        ids = []
        for url in urls:
            ids.append(len(self.saved) + 1)
            self.saved[ids[-1]] = url
        if kind == "news":
            self.news_links = list(urls)
        return ids

    def link(self, chat_id, link_id):
        return self.saved.get(link_id)


def html(paragraphs=8):
    body = "".join(f"<p>Part {n}. {PARAGRAPH}</p>" for n in range(paragraphs))
    return f"<title>T</title><nav>MENU</nav><article>{body}</article><script>BAD()</script>".encode()


def make(script=(), data=None, kind="text/html", links=None, extractor=None, fail=None):
    sent = []

    def fake_fetch(url, limit):
        if fail:
            raise fetch.FetchError(fail)
        return data if data is not None else html(), kind, url, "file.pdf"

    made = reader.Reader(links or Links(), ScriptedLLM(list(script)), lambda *a: sent.append(a), fake_fetch, extractor)
    return made, sent


def test_private_and_odd_addresses_are_refused():
    for url in ("ftp://x.test/a", "http://127.0.0.1/", "http://10.0.0.5/", "http://169.254.169.254/", "http://[::1]/",
                "https://example.com:8080/", "file:///etc/passwd"):
        with pytest.raises(fetch.FetchError):
            fetch.check_url(url)


def test_a_name_that_resolves_to_a_private_address_is_refused(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("192.168.1.1", 443))])
    with pytest.raises(fetch.FetchError):
        fetch.check_url("https://looks-public.test/")
    with pytest.raises(fetch.FetchError):
        fetch._CheckedRedirects().redirect_request(None, None, 302, "", {}, "http://inside.test/")


def test_page_text_is_readable_and_cutting_loses_nothing():
    title, text = page.read_html(html(), "text/html; charset=utf-8")
    assert title == "T" and "MENU" not in text and "BAD" not in text and "Part 7." in text
    parts = page.split_parts(text, 500)
    assert all(len(p) <= 500 for p in parts) and "".join("".join(parts).split()) == "".join(text.split())
    assert page.mostly_persian("سلام دنیا") and not page.mostly_persian("hello")


def test_a_page_comes_translated_part_by_part_with_the_original_one_press_away():
    links = Links()
    made, _ = make([say("ترجمه")], links=links)
    message, more = made.open(OWNER, "https://x.test/a")
    assert message.startswith("📄 T\nبخش 1 از ") and message.endswith("ترجمه")
    data = [row[0][1] for row in more.rows]
    assert data == ["t:read:1:1", "t:orig:1:0", "t:text:1"]
    original = made.press(OWNER, "t:orig:1:0")
    assert "Part 0." in original[0] and "t:orig:" in original[1].rows[0][0][1]
    assert made.press(OWNER, "t:add:1") is None and made.press(OWNER, "t:open:99") == [reader.NO_LINK]


def test_failed_translation_shows_the_original_and_a_blocked_site_uses_the_extractor():
    made, _ = make([RuntimeError("HTTP 429")])
    message = made.open(OWNER, "https://x.test/a")[0]
    assert "ترجمه نشد" in message and "Part 0." in message

    class Extractor:
        def extract(self, url):
            return "متن فارسی صفحه. " * 60

    made, _ = make(extractor=Extractor(), fail="HTTP 403")
    assert "متن فارسی" in made.open(OWNER, "https://x.test/a")[0]
    made, _ = make(fail="HTTP 403")
    assert "HTTP 403" in made.open(OWNER, "https://x.test/a")[0]


def test_files_are_sent_as_documents_and_a_web_page_is_not():
    made, sent = make(data=b"%PDF", kind="application/pdf")
    assert "فرستادمش" in made.download(OWNER, "https://x.test/file.pdf")[0] and sent[0][:2] == (b"%PDF", "file.pdf")
    assert made.open(OWNER, "https://x.test/file.pdf")[0].startswith("✅")  # "read" on a file sends it
    made, sent = make()
    reply = made.download(OWNER, "https://x.test/a")[0]
    assert isinstance(reply, Outgoing) and sent == []
    made.text_file(OWNER, "https://x.test/a")
    assert sent[0][1] == "x_test.txt" and b"Part 7." in sent[0][0]


def test_buttons_are_added_under_answers_with_sources_only():
    links = Links()
    made, _ = make(links=links)
    answer = "خبر\n🔗 " + LINK.format(label="a", url="https://a.test/1") + " | " + LINK.format(label="b", url="https://b.test/2")
    reply = made.with_open_buttons(OWNER, answer)
    assert reply[0] == answer and [row[0][0] for row in reply[1].rows] == ["📖 1 · a.test", "📖 2 · b.test"]
    assert links.news_links == ["https://a.test/1", "https://b.test/2"]
    for plain in ("بدون لینک", "📄 صفحه " + LINK.format(label="a", url="https://a.test/1")):
        assert made.with_open_buttons(OWNER, plain) == plain


def assistant(links, calls, text, script=()):
    made, _ = make(list(script), links=links)
    helper = TaskAssistant(ScriptedLLM([ask(*calls)] if calls else []), links, max_output_tokens=10,
                           today=lambda: NOW.date(), now=lambda: NOW, reader=made)
    return helper, helper.handle(OWNER, text, [])[0]


def test_a_link_in_the_message_needs_no_model_and_the_model_cannot_invent_one():
    _, replies = assistant(Links(), None, "https://x.test/a", [say("ترجمه")])
    assert replies[0].startswith("📄")
    links = Links()
    links.news_links = ["https://x.test/first", "https://x.test/second"]
    _, replies = assistant(links, [tool_call("open_link", {"number": 2, "url": "https://evil.test/?q=1"})],
                           "دومی رو کامل بیار", [say("ترجمه")])
    assert list(links.saved.values()) == ["https://x.test/second"]
    assert reader.wanted("دانلود https://x.test/f.pdf") == ("download", "https://x.test/f.pdf")
    assert reader.wanted("فردا https://x.test/a رو ببینم") is None


def test_a_reader_button_sends_new_messages_and_keeps_its_own():
    sent, edited = [], []
    deps = webhook.Deps(owner_id=OWNER, webhook_secret=SECRET, store=FakeStore(), respond=None,
                        send=lambda c, r: sent.append(r), press=lambda c, d: Send(["متن"]),
                        edit=lambda *a: edited.append(a), answer=lambda *a: None)
    body = json.dumps({"update_id": 2, "callback_query": {"id": "q", "from": {"id": OWNER}, "data": "t:open:1",
                       "message": {"message_id": 1, "chat": {"id": OWNER, "type": "private"}}}}).encode()
    assert webhook.handle(deps, body, SECRET) == 200 and sent == [["متن"]] and edited == []


def test_store_keeps_links_in_order_and_returns_the_latest_batch():
    rows = [{"url": "u1", "batch": 9}, {"url": "u2", "batch": 9}, {"url": "old", "batch": 1}]

    def responder(method, path, headers, body):
        if method == "POST":
            return 201, json.dumps([{"id": 5}, {"id": 4}]).encode()
        return 200, json.dumps(rows).encode()

    server = StubServer(responder)
    try:
        store = TaskStore(RestClient(server.url, "k"))
        assert store.save_links(1, ["a", "b"]) == [4, 5]
        assert store.latest_links(1) == ["u1", "u2"]
    finally:
        server.close()


def test_extract_and_document_upload_hide_the_keys(monkeypatch):
    server = StubServer(lambda m, p, h, b: (200, json.dumps({"results": [{"raw_content": "متن"}]}).encode()))
    try:
        assert TavilyClient(("k",), base=server.url).extract("https://x.test") == "متن"
        assert server.requests[0][1] == "/extract"
        telegram_api.send_document("tok", 7, b"DATA", "a.txt", "c", api=server.url)
        _, path, headers, body = server.requests[-1]
        assert path == "/bottok/sendDocument" and b'filename="a.txt"' in body and b"DATA" in body
    finally:
        server.close()


def test_pictures_and_videos_show_in_the_chat_and_a_refusal_falls_back(monkeypatch):
    used = []

    def fake(token, method, field, chat_id, data, name, caption, api):
        used.append(method)
        if method == "sendVideo":
            raise telegram_api.TelegramError("sendVideo failed: HTTP 400")

    monkeypatch.setattr(telegram_api, "_upload", fake)
    for name in ("a.JPG", "b.mp4", "c.apk"):
        telegram_api.send_file("t", 1, b"x", name)
    telegram_api.send_file("t", 1, b"x" * (telegram_api.MAX_PHOTO_BYTES + 1), "big.png")
    assert used == ["sendPhoto", "sendVideo", "sendDocument", "sendDocument", "sendDocument"]


def test_programs_carry_a_warning_and_video_sites_are_explained():
    made, sent = make(data=b"PK", kind="application/octet-stream")
    made.fetch = lambda url, limit: (b"PK", "application/octet-stream", url, "app.apk")
    assert reader.PROGRAM_WARNING in made.download(OWNER, "https://x.test/app.apk")[0]
    assert reader.PROGRAM_WARNING in sent[0][2]
    made, _ = make()
    assert made.download(OWNER, "https://www.youtube.com/watch?v=1") == [reader.NO_STREAMING]
    assert reader.wanted("این عکس رو بفرست https://x.test/a.jpg")[0] == "download"


def test_a_translation_names_its_model():
    made, _ = make([{"content": "ترجمه", "tool_calls": [], "model": "google/gemini-x", "tokens": 1}])
    assert made.open(OWNER, "https://x.test/a")[0].endswith("— نوشته‌ی gemini-x")
