"""Tasks: dates, the store's filters, proposals, button presses and the webhook around them."""
import json
from datetime import date

import pytest

from core import chat, webhook
from core.assistant import BUTTON_CANCEL, BUTTON_STALE, PENDING_NOTE, TaskAssistant, list_text
from core.outgoing import Outgoing
from services import telegram_api, telegram_format
from services.supabase_rest import RestClient, StoreError
from services.tasks import TaskStore
from tests.fakes import (OWNER, SECRET, FakeStore, ScriptedLLM, Sender, StubServer, ask, say, tool_call)
from tests.test_chat import make
from utils import jalali

TODAY = date(2026, 12, 27)  # Sunday, 6 Dey 1405


class FakeTasks:
    def __init__(self, rows=None, fail=False):
        self.rows, self.fail = {r["id"]: r for r in rows or []}, fail

    def open_tasks(self, chat_id):
        if self.fail:
            raise StoreError("HTTP 404: no table")
        return [r for r in self.rows.values() if r["status"] == "open"]

    def settings(self, chat_id):
        return {}

    def latest_links(self, chat_id):
        return list(getattr(self, "news_links", []))

    def topics(self, chat_id):
        return [dict(t) for t in getattr(self, "followed", {}).values() if t["status"] == "open"]

    def set_topic_schedule(self, chat_id, topic_id, schedule):
        topic = self.followed.get(topic_id)
        if not topic or topic["status"] != "open":
            return None
        topic.update(schedule, last_sent=None)
        return topic

    def add_topic_pending(self, chat_id, title, query, schedule=None):
        self.followed = getattr(self, "followed", {})
        number = len(self.followed) + 1
        self.followed[number] = {"id": number, "title": title, "query": query, "status": "pending", "seen": [],
                                 "last_sent": None, **(schedule or {})}
        return number

    def _topic_move(self, topic_id, old, new):
        topic = self.followed.get(topic_id)
        if not topic or topic["status"] != old:
            return None
        topic["status"] = new
        return topic

    def confirm_topic(self, chat_id, topic_id):
        return self._topic_move(topic_id, "pending", "open")

    def discard_topic(self, chat_id, topic_id):
        return self._topic_move(topic_id, "pending", "gone")

    def remove_topic(self, chat_id, topic_id):
        return self._topic_move(topic_id, "open", "gone")

    def claim_topic(self, chat_id, topic_id, today, next_due=None):
        topic = self.followed[topic_id]
        if topic["last_sent"] and topic["last_sent"] >= today:
            return False
        topic["last_sent"] = today
        if next_due:
            topic["next_due"] = next_due
        return True

    def save_seen(self, chat_id, topic_id, seen):
        self.followed[topic_id]["seen"] = seen

    def _plan_move(self, plan, old, new):
        rows = [r for r in self.rows.values() if r["status"] == old and r.get("plan") and plan in (None, r["plan"])]
        for r in rows:
            r["status"] = new
        return len(rows)

    def confirm_plan(self, chat_id, plan):
        return self._plan_move(plan, "pending", "open")

    def discard_plan(self, chat_id, plan=None):
        return self._plan_move(plan, "pending", "gone")

    def remove_plan(self, chat_id, plan):
        rows = [r for r in self.rows.values() if r["status"] == "open" and r.get("plan") == plan
                and r["title"].startswith("📚")]
        for r in rows:
            r["status"] = "gone"
        return len(rows)

    def pending_tasks(self, chat_id):
        return [dict(r) for r in self.rows.values() if r["status"] == "pending" and not r.get("plan")]

    def add_pending(self, chat_id, title, due, remind_at=None, extra=None):
        number = max(self.rows, default=0) + 1
        self.rows[number] = dict(extra or {}, id=number, title=title, due=due, remind_at=remind_at, status="pending")
        return number

    def _move(self, task_id, old, new):
        row = self.rows.get(task_id)
        if not row or row["status"] != old:
            return None
        row["status"] = new
        return row

    def confirm(self, chat_id, task_id):
        return self._move(task_id, "pending", "open")

    def discard(self, chat_id, task_id):
        return self._move(task_id, "pending", "gone")

    def finish(self, chat_id, task_id):
        return self._move(task_id, "open", "done")

    def remove(self, chat_id, task_id):
        return self._move(task_id, "open", "gone")


def row(number, title="تمرین", due=None, status="open"):
    return {"id": number, "title": title, "due": due, "status": status}


def assistant(script, tasks=None):
    llm, tasks = ScriptedLLM(script), tasks or FakeTasks()
    return TaskAssistant(llm, tasks, max_output_tokens=100, today=lambda: TODAY), llm, tasks


def test_jalali_conversion():
    assert jalali.to_jalali(TODAY) == (1405, 10, 6)
    assert jalali.from_jalali(1405, 1, 1) == date(2026, 3, 21)
    assert jalali.from_jalali(1403, 12, 30) == date(2025, 3, 20)
    with pytest.raises(ValueError):
        jalali.from_jalali(1404, 12, 30)


def test_adding_is_only_proposed_until_the_button_is_pressed():
    helper, llm, tasks = assistant([ask(tool_call("add_task", {"title": "امتحان شبکه", "due": "2026-12-31"}))])
    replies, memory = helper.handle(1, "پنجشنبه امتحان شبکه دارم", [])
    proposal = replies[0]
    assert isinstance(proposal, Outgoing) and "پنجشنبه 10 دی" in proposal.text and "4 روز دیگه" in proposal.text
    assert tasks.rows[1]["status"] == "pending" and "امتحان شبکه" in memory
    assert "پنجشنبه 10 دی (2026-12-31)" in llm.calls[0]["messages"][0]["content"]
    assert "✅ ثبت شد" in helper.press(1, proposal.buttons[0][1]) and tasks.rows[1]["status"] == "open"
    assert helper.press(1, proposal.buttons[0][1]) == BUTTON_STALE


def test_a_jalali_date_is_converted_by_code_and_bad_input_saves_nothing():
    helper, _, tasks = assistant([ask(tool_call("add_task", {"title": "پروژه", "due_jalali": "1405-11-20"}))])
    helper.handle(1, "x", [])
    assert tasks.rows[1]["due"] == jalali.from_jalali(1405, 11, 20)
    for arguments in ({"title": "x", "due": "2026-13-40"}, {"title": ""}, {"title": "x" * 201}, "not json"):
        helper, _, tasks = assistant([ask(tool_call("add_task", arguments))])
        replies, _ = helper.handle(1, "x", [])
        assert isinstance(replies[0], str) and tasks.rows == {}


def test_done_and_delete_need_an_open_task_and_a_button():
    tasks = FakeTasks([row(3)])
    helper, _, _ = assistant([ask(tool_call("complete_task", {"id": 3}), tool_call("delete_task", {"id": 9}, "c2"))],
                             tasks)
    replies, _ = helper.handle(1, "تمرین رو انجام دادم", [])
    assert tasks.rows[3]["status"] == "open" and isinstance(replies[1], str)
    assert helper.press(1, "t:no:3") == BUTTON_CANCEL and tasks.rows[3]["status"] == "open"
    assert "✅" in helper.press(1, replies[0].buttons[0][1]) and tasks.rows[3]["status"] == "done"
    assert helper.press(1, "something else") == BUTTON_STALE


def test_list_is_written_by_code_and_grouped():
    tasks = [row(1, "دیر", date(2026, 12, 25)), row(2, "الان", TODAY), row(3, "بعد", date(2027, 1, 2)), row(4, "روزی")]
    text = list_text(tasks, TODAY)
    assert text.index("عقب‌افتاده") < text.index("امروز") < text.index("بعداً") < text.index("بدون تاریخ")
    assert "2 روز گذشته" in text
    helper, _, _ = assistant([ask(tool_call("show_tasks", {}))], FakeTasks(tasks))
    assert helper.handle(1, "چی دارم؟", [])[0] == [text]


def test_a_claim_without_a_tool_call_is_corrected():
    helper, _, _ = assistant([say("باشه، ثبت کردم."), say("سلام!")])
    assert PENDING_NOTE in helper.handle(1, "x", [])[0]
    assert helper.handle(1, "سلام", [])[0] == "سلام!"


def test_chat_uses_the_assistant_saves_memory_and_survives_a_missing_table():
    helper, _, _ = assistant([ask(tool_call("add_task", {"title": "خرید"}))])
    responder, llm, memory, usage = make(assistant=helper)
    reply = responder.respond(1, "باید خرید کنم")
    assert isinstance(reply[0], Outgoing) and llm.calls == [] and usage.n == 1
    assert memory.saved[0][1] == "باید خرید کنم" and "خرید" in memory.saved[0][2]

    broken, _, _ = assistant([], FakeTasks(fail=True))
    responder, llm, _, _ = make(assistant=broken)
    reply = responder.respond(1, "سلام")
    assert reply == "جواب مدل" + chat.TASKS_UNAVAILABLE and len(llm.calls) == 1
    assert "selftest" in responder.respond(1, "/tasks")


def button(data="t:add:1", user=OWNER, chat_type="private", update_id=5):
    return json.dumps({"update_id": update_id, "callback_query": {
        "id": "cb", "from": {"id": user}, "data": data,
        "message": {"message_id": 7, "chat": {"id": 999, "type": chat_type}}}}).encode()


def deps(press):
    log = {"edit": [], "answer": [], "send": Sender()}
    made = webhook.Deps(owner_id=OWNER, webhook_secret=SECRET, store=FakeStore(), send=log["send"],
                        respond=lambda c, t: "x", press=press, edit=lambda *a: log["edit"].append(a),
                        answer=lambda *a: log["answer"].append(a))
    return made, log


def test_button_press_runs_once_and_only_for_the_owner():
    pressed = []
    made, log = deps(lambda chat_id, data: pressed.append(data) or "done")
    for body in (button(user=1, update_id=1), button(chat_type="group", update_id=2)):
        assert webhook.handle(made, body, SECRET) == 200
    assert webhook.handle(made, button(), "wrong") == 403 and pressed == []
    assert webhook.handle(made, button(), SECRET) == 200
    assert webhook.handle(made, button(), SECRET) == 200
    assert pressed == ["t:add:1"] and log["edit"] == [(999, 7, "done")] and log["answer"] == [("cb", "")]


def test_a_failed_button_keeps_the_buttons_and_says_so():
    def boom(chat_id, data):
        raise StoreError("down")

    made, log = deps(boom)
    assert webhook.handle(made, button(), SECRET) == 200
    assert log["edit"] == [] and log["answer"] == [("cb", webhook.BUTTON_FAILED)]


def test_store_filters_every_change_by_chat_and_status():
    server = StubServer(lambda m, p, h, b: (200, b'[{"id": 4, "title": "t", "due": "2026-12-31"}]'))
    try:
        store = TaskStore(RestClient(server.url, "k"))
        assert store.confirm(9, 4)["due"] == date(2026, 12, 31)
        store.remove(9, 4)
        assert server.requests[0][:2] == ("PATCH", "/rest/v1/agent_tasks?id=eq.4&chat_id=eq.9&status=eq.pending")
        assert server.requests[1][1].endswith("status=eq.open")
    finally:
        server.close()


def test_buttons_are_sent_and_a_later_failure_does_not_raise(monkeypatch):
    calls = []

    def fake(token, method, payload, timeout=10):
        calls.append((method, payload))
        if len(calls) == 2:
            raise telegram_api.TelegramError("sendMessage failed: HTTP 500")

    monkeypatch.setattr(telegram_api, "call", fake)
    item = Outgoing("ثبت کنم؟ <x>", [("✅", "t:add:1")])
    telegram_format.send_reply("t", 1, [item, "دوم"])
    markup = calls[0][1]["reply_markup"]["inline_keyboard"]
    assert markup == [[{"text": "✅", "callback_data": "t:add:1"}]] and "&lt;x&gt;" in calls[0][1]["text"]
