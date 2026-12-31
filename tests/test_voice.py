"""Voice: fetched from the messenger it came from, transcribed, shown back, then handled like text."""
import io
import json
import wave

import pytest

from core import webhook
from core.voice import FAILED, TOO_BIG, VoiceError, make_listener
from services import speech, telegram_api
from tests.fakes import OWNER, SECRET, FakeStore, Sender, StubServer


def message(voice, user=OWNER, update_id=9):
    return json.dumps({"update_id": update_id, "message": {"from": {"id": user}, "chat": {"id": 7, "type": "private"},
                                                           "voice": voice}}).encode()


def deps(listen):
    sent, asked = Sender(), []
    made = webhook.Deps(owner_id=OWNER, webhook_secret=SECRET, store=FakeStore(), send=sent,
                        respond=lambda c, t: asked.append(t) or "جواب", listen=listen)
    sent_replies = []
    made.send = lambda chat_id, reply: sent_replies.append(reply)
    return made, sent_replies, asked


def test_a_voice_is_heard_shown_and_answered_only_for_the_owner():
    heard = []
    made, sent, asked = deps(lambda voice: heard.append(voice["file_id"]) or "فردا کلاس دارم")
    webhook.handle(made, message({"file_id": "F"}, user=1, update_id=1), SECRET)
    assert heard == [] and sent == []
    webhook.handle(made, message({"file_id": "F"}), SECRET)
    assert asked == ["فردا کلاس دارم"] and sent == [["🎙 شنیدم: «فردا کلاس دارم»", "جواب"]]


def test_a_failed_voice_says_so_and_nothing_is_asked():
    def listen(voice):
        raise VoiceError("نشد")

    made, sent, asked = deps(listen)
    assert webhook.handle(made, message({"file_id": "F"}), SECRET) == 200
    assert sent == ["نشد"] and asked == []


def test_the_transcriber_sends_a_multipart_request_and_rotates_keys():
    def responder(method, path, headers, body):
        if headers["Authorization"].endswith("limited"):
            return 429, b"{}"
        return 200, json.dumps({"text": " سلام "}).encode()

    server = StubServer(responder)
    try:
        heard = speech.Transcriber(("limited", "good"), base=server.url).transcribe(b"AUDIO", "voice.ogg")
        assert heard == "سلام"
        _, path, headers, body = server.requests[-1]
        assert path == "/audio/transcriptions" and "multipart/form-data" in headers["Content-Type"]
        assert b'filename="voice.ogg"' in body and b"AUDIO" in body and b"whisper-large-v3" in body
        assert speech.HINT.encode() in body
    finally:
        server.close()


def test_file_names_and_the_silent_test_recording():
    assert speech.file_name("voice/file_1.oga", "audio/ogg") == "voice.ogg"
    assert speech.file_name("abc", "audio/mpeg") == "voice.mpeg"
    with wave.open(io.BytesIO(speech.silence())) as recording:
        assert recording.getframerate() == 16000


def test_the_listener_downloads_from_its_messenger_and_hides_the_token(monkeypatch):
    calls = []
    monkeypatch.setattr(telegram_api, "call", lambda token, method, payload, api=None: {"file_path": "v/1.oga"})
    monkeypatch.setattr(telegram_api, "download", lambda token, path, limit, api=None: calls.append(api) or b"x")

    class Heard:
        def transcribe(self, data, name):
            return "متن"

    assert make_listener("t", Heard(), api="https://bale.test")({"file_id": "F"}) == "متن"
    assert calls == ["https://bale.test"]
    with pytest.raises(VoiceError) as info:
        make_listener("t", Heard())({"file_id": "F", "file_size": 30 * 1024 * 1024})
    assert str(info.value) == TOO_BIG

    def broken(*a, **k):
        raise telegram_api.TelegramError("getFile failed: HTTP 400")

    monkeypatch.setattr(telegram_api, "call", broken)
    with pytest.raises(VoiceError) as info:
        make_listener("secret-token", Heard())({"file_id": "F"})
    assert "secret-token" not in str(info.value) and "HTTP 400" in str(info.value)
    assert FAILED.split("(")[0] in str(info.value)


def test_an_echo_of_the_hint_counts_as_silence():
    server = StubServer(lambda m, p, h, b: (200, json.dumps({"text": speech.HINT[:40]}).encode()))
    try:
        assert speech.Transcriber(("k",), base=server.url).transcribe(b"x", "voice.ogg") == ""
    finally:
        server.close()
