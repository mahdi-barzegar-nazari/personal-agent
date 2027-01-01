"""YouTube: links parsed by code, cheap calls, copy buttons, and no video is ever downloaded."""
import json

from core import youtube as tube
from core.assistant import TaskAssistant
from core.outgoing import Outgoing, Send
from core.web import usable
from services import telegram_api
from services.youtube import YouTubeClient, YouTubeError
from tests.fakes import OWNER, ScriptedLLM, StubServer, ask, tool_call
from tests.test_reminders import NOW, TimerTasks
from tests.test_web import RESULT

VIDEO_ID, CHANNEL_ID = "abcdefghijk", "UC" + "x" * 22
VIDEO = {"id": VIDEO_ID, "snippet": {"title": "آهنگ", "channelTitle": "کانال", "channelId": CHANNEL_ID,
                                     "publishedAt": "2023-12-31T10:00:00Z", "description": "توضیح",
                                     "thumbnails": {"default": {"url": "https://i.test/s.jpg", "width": 120},
                                                    "maxres": {"url": "https://i.test/l.jpg", "width": 1280}}},
         "statistics": {"viewCount": "2334385"}, "contentDetails": {"duration": "PT3M28S"}}


class Client:
    def __init__(self):
        self.calls = []

    def search(self, query, kind="video", count=6):
        self.calls.append(("search", kind, query))
        return [CHANNEL_ID] if kind == "channel" else [VIDEO_ID]

    def videos(self, ids):
        return [VIDEO for _ in ids]

    def channel(self, channel_id=None, handle=None):
        self.calls.append(("channel", channel_id or handle))
        return {"id": CHANNEL_ID, "snippet": {"title": "دگم"}, "statistics": {"videoCount": "40"},
                "contentDetails": {"relatedPlaylists": {"uploads": "UU1"}}}

    def uploads(self, playlist_id, count=8, page=""):
        self.calls.append(("uploads", page))
        return [VIDEO_ID], "" if page else "NEXT"


def make():
    client, sent, fetched = Client(), [], []
    made = tube.YouTube(client, lambda url, limit: fetched.append(url) or (b"JPG", "image/jpeg", url, "x.jpg"),
                        lambda *a: sent.append(a))
    return made, client, sent, fetched


def test_links_of_every_shape_are_recognised():
    for url in (f"https://youtu.be/{VIDEO_ID}?si=1", f"https://www.youtube.com/watch?v={VIDEO_ID}&t=3",
                f"https://m.youtube.com/shorts/{VIDEO_ID}"):
        assert tube.parse_link(url) == ("video", VIDEO_ID), url
    assert tube.parse_link(f"https://youtube.com/channel/{CHANNEL_ID}") == ("channel", CHANNEL_ID)
    assert tube.parse_link("https://www.youtube.com/@name") == ("handle", "@name")
    assert tube.parse_link("https://notyoutube.com/watch?v=" + VIDEO_ID) is None
    assert tube.duration("PT1H2M3S") == "1:02:03" and tube.duration("PT45S") == "0:45"


def test_a_video_card_has_the_details_and_a_copy_button():
    made, _, sent, fetched = make()
    card = made.video(VIDEO_ID)[0]
    assert "2,334,385" in card.text and "3:28" in card.text and "2023-12-31" in card.text
    assert card.rows[0][0] == ("📋 کپی لینک", {"copy": f"https://youtu.be/{VIDEO_ID}"})
    keys = telegram_api.keyboard([], [], card.rows)["inline_keyboard"]
    assert keys[0][0]["copy_text"] == {"text": f"https://youtu.be/{VIDEO_ID}"} and "callback_data" in keys[0][1]
    assert "فرستادم" in made.press(f"t:ytthumb:{VIDEO_ID}")[0]
    assert fetched == ["https://i.test/l.jpg"] and sent[0][1] == f"{VIDEO_ID}.jpg"
    assert "توضیح" in made.press(f"t:ytdesc:{VIDEO_ID}")[0]


def test_a_channel_by_name_lists_its_newest_videos_and_pages_on():
    made, client, _, _ = make()
    reply = made.channel(name="دگم نباش")[0]
    assert isinstance(reply, Outgoing) and "آخرین ویدیوها" in reply.text and f"youtu.be/{VIDEO_ID}" in reply.text
    assert client.calls[0] == ("search", "channel", "دگم نباش")
    older = reply.rows[-1][0][1]
    assert older == f"t:ytch:{CHANNEL_ID}:NEXT" and len(older.encode()) <= 64
    assert "قدیمی‌تر" in made.press(older)[0].text and ("uploads", "NEXT") in client.calls
    assert made.press("t:add:1") is None


def test_the_assistant_uses_youtube_for_links_and_requests():
    made, client, _, _ = make()
    helper = TaskAssistant(ScriptedLLM([ask(tool_call("youtube", {"action": "search", "query": "آهنگ بیت"}))]),
                           TimerTasks(), max_output_tokens=10, today=lambda: NOW.date(), now=lambda: NOW, youtube=made)
    assert "آهنگ" in helper.handle(OWNER, f"https://youtu.be/{VIDEO_ID}", [])[0][0].text  # no model for a link
    assert "یوتیوب: آهنگ بیت" in helper.handle(OWNER, "آهنگ بیت رو پیدا کن", [])[0][0].text
    assert isinstance(helper.press(OWNER, f"t:ytv:{VIDEO_ID}"), Send)
    off = TaskAssistant(ScriptedLLM([]), TimerTasks(), max_output_tokens=10, today=lambda: NOW.date(),
                        now=lambda: NOW)
    assert off.handle(OWNER, f"https://youtu.be/{VIDEO_ID}", [])[0] == [tube.OFF]


def test_the_key_goes_in_a_header_and_keys_take_over():
    def responder(method, path, headers, body):
        if headers.get("X-goog-api-key", headers.get("X-Goog-Api-Key")) == "used-up":
            return 403, b'{"error": {"message": "quotaExceeded"}}'
        return 200, json.dumps({"items": [{"id": {"videoId": VIDEO_ID}}]}).encode()

    server = StubServer(responder)
    try:
        assert YouTubeClient(("used-up", "good"), base=server.url).search("q") == [VIDEO_ID]
        assert "good" not in server.requests[-1][1] and "part=id" in server.requests[-1][1]
        try:
            YouTubeClient(("used-up",), base=server.url).search("q")
        except YouTubeError as exc:
            assert "سهمیه" in str(exc) and "used-up" not in str(exc)
        else:
            raise AssertionError("expected an error")
    finally:
        server.close()


def test_youtube_is_not_thrown_away_when_the_question_is_about_it():
    items = [dict(RESULT, url="https://www.youtube.com/x")]
    assert usable(items, "آخرین ویدیو یوتیوب چیه") == items and usable(items, "آخرین خبر") == []
