"""Pictures: read by Gemini, dates proposed as one group, nothing saved without the button."""
import json
from datetime import timedelta

from core import vision, webhook
from core.assistant import TaskAssistant
from core.outgoing import Outgoing
from services import telegram_api
from tests.fakes import OWNER, SECRET, FakeStore, ScriptedLLM, say
from tests.test_reminders import NOW, TimerTasks

TODAY = NOW.date()


def answer(items, reply="برنامه‌ی امتحان"):
    return say("```json\n" + json.dumps({"reply": reply, "items": items}, ensure_ascii=False) + "\n```")


def assistant(tasks, script):
    llm = ScriptedLLM(script)
    return TaskAssistant(ScriptedLLM([]), tasks, max_output_tokens=10, today=lambda: TODAY, now=lambda: NOW,
                         eyes=vision.Vision(llm)), llm


def test_dates_in_a_picture_are_proposed_together_and_saved_by_one_button():
    tasks = TimerTasks()
    items = [{"title": "فیزیک", "date": (TODAY + timedelta(days=9)).isoformat(), "time": "8"},
             {"title": "ریاضی", "date_jalali": "1405-11-01"}, {"title": "قدیمی", "date": "2020-01-01"},
             {"title": "نامعلوم"}]
    made, llm = assistant(tasks, [answer(items)])
    replies, memory = made.look(OWNER, b"IMG", "image/jpeg", "ثبتشون کن")
    text, proposal = replies
    assert text == "برنامه‌ی امتحان" and isinstance(proposal, Outgoing) and "فیزیک (ساعت 08:00)" in proposal.text
    assert "گذشته" in proposal.text and "خوانا" in proposal.text and "فیزیک" in memory
    assert [r["status"] for r in tasks.rows.values()] == ["pending", "pending"]
    sent = llm.calls[0]["messages"][0]["content"]
    assert sent[1]["image_url"]["url"].startswith("data:image/jpeg;base64,") and "ثبتشون کن" in sent[0]["text"]
    assert "2 مورد" in made.press(OWNER, proposal.buttons[0][1])
    assert [r["status"] for r in tasks.rows.values()] == ["open", "open"]


def test_a_picture_without_dates_or_without_gemini():
    made, _ = assistant(TimerTasks(), [say("متنِ ساده، نه JSON")])
    assert made.look(OWNER, b"x", "image/png", "")[0] == ["متنِ ساده، نه JSON"]
    off = TaskAssistant(ScriptedLLM([]), TimerTasks(), max_output_tokens=10, today=lambda: TODAY, now=lambda: NOW)
    assert off.look(OWNER, b"x", "image/png", "")[0] == [vision.OFF]


def test_the_largest_photo_is_taken_and_only_images_count():
    photo = [{"file_id": "s", "width": 90, "height": 90}, {"file_id": "l", "width": 900, "height": 900}]
    assert vision.image_of({"photo": photo})["file_id"] == "l"
    assert vision.image_of({"document": {"file_id": "d", "mime_type": "image/png"}})["file_id"] == "d"
    assert vision.image_of({"document": {"mime_type": "application/pdf"}}) is None and vision.image_of({}) is None


def test_the_image_type_comes_from_the_bytes_when_not_given(monkeypatch):
    monkeypatch.setattr(telegram_api, "call", lambda *a, **k: {"file_path": "p/1"})
    monkeypatch.setattr(telegram_api, "download", lambda *a, **k: b"\x89PNG....")
    assert vision.fetch_image("t", {"file_id": "f"})[1] == "image/png"
    try:
        vision.fetch_image("t", {"file_id": "f", "file_size": vision.MAX_IMAGE_BYTES + 1})
    except vision.VisionError as exc:
        assert "10" in str(exc)
    else:
        raise AssertionError("too large was accepted")


def test_only_the_owners_pictures_are_looked_at():
    seen, sent = [], []
    deps = webhook.Deps(owner_id=OWNER, webhook_secret=SECRET, store=FakeStore(), respond=None,
                        send=lambda c, r: sent.append(r), see=lambda c, p, cap: seen.append((p["file_id"], cap)) or "دیدم")
    for user, update_id in ((1, 1), (OWNER, 2)):
        body = {"update_id": update_id, "message": {"from": {"id": user}, "chat": {"id": 7, "type": "private"},
                "photo": [{"file_id": "F", "width": 1, "height": 1}], "caption": "چیه؟"}}
        webhook.handle(deps, json.dumps(body).encode(), SECRET)
    assert seen == [("F", "چیه؟")] and sent == ["دیدم"]
