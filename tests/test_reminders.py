"""Reminders and the morning brief: times computed by code, one send per claim, and the timer endpoint."""
import io
import json
from datetime import date, datetime, timedelta

import app
from config import Settings
from core import webhook
from core.assistant import REMINDERS_OFF, TEHRAN, TaskAssistant
from core.outgoing import Outgoing
from core.scheduler import Scheduler
from services.supabase_rest import RestClient
from services.tasks import TaskStore
from tests.fakes import OWNER, SECRET, FakeStore, ScriptedLLM, StubServer, ask, tool_call
from tests.test_tasks import FakeTasks

NOW = datetime(2026, 12, 27, 14, 0, tzinfo=TEHRAN)


class TimerTasks(FakeTasks):
    def __init__(self, rows=None, brief=None, last_brief=None):
        super().__init__(rows)
        self.config = {"brief_time": brief, "last_brief": last_brief}

    def move_reminder(self, chat_id, task_id, old, new):
        row = self.rows[task_id]
        if row["remind_at"] != old:
            return None
        row.update(remind_at=new, due=new.date())
        return row

    def settings(self, chat_id):
        return dict(self.config)

    def set_brief(self, chat_id, brief_time, last_brief):
        self.config.update(brief_time=brief_time, last_brief=last_brief)

    def touch_tick(self, chat_id, now):
        self.config["last_tick"] = now

    def due_reminders(self, chat_id, now):
        return [r for r in self.rows.values() if r["status"] == "open" and r.get("remind_at")
                and not r.get("reminded_at") and r["remind_at"] <= now]

    def claim_reminder(self, chat_id, task_id, now):
        row = self.rows[task_id]
        if row.get("reminded_at"):
            return None
        row["reminded_at"] = now
        return row

    def release_reminder(self, chat_id, task_id):
        self.rows[task_id]["reminded_at"] = None

    def claim_brief(self, chat_id, today):
        if self.config["last_brief"] and self.config["last_brief"] >= today:
            return False
        self.config["last_brief"] = today
        return True

    def release_brief(self, chat_id, previous):
        self.config["last_brief"] = previous


def assistant(arguments, tool="add_task", **options):
    tasks = TimerTasks()
    helper = TaskAssistant(ScriptedLLM([ask(tool_call(tool, arguments))]), tasks, max_output_tokens=10,
                           today=lambda: NOW.date(), now=lambda: NOW, **options)
    return helper, tasks, helper.handle(1, "x", [])[0]


def test_reminder_times_are_computed_by_code():
    for arguments, expected in (({"title": "t", "remind_time": "17:00"}, NOW.replace(hour=17)),
                                ({"title": "t", "remind_time": "۹"}, NOW.replace(hour=9) + timedelta(days=1)),
                                ({"title": "t", "remind_in_minutes": 90}, NOW + timedelta(minutes=90)),
                                ({"title": "t", "due": "2026-12-31", "remind_time": "8:30"},
                                 datetime(2026, 12, 31, 8, 30, tzinfo=TEHRAN))):
        _, tasks, replies = assistant(arguments)
        assert tasks.rows[1]["remind_at"] == expected and tasks.rows[1]["due"] == expected.date()
        assert f"{expected:%H:%M}" in replies[0].text and REMINDERS_OFF not in replies[0].text
    for bad in ({"title": "t", "due": "2026-12-27", "remind_time": "9:00"}, {"title": "t", "remind_time": "25:00"}):
        _, tasks, replies = assistant(bad)
        assert tasks.rows == {} and isinstance(replies[0], str)
    assert REMINDERS_OFF in assistant({"title": "t", "remind_time": "17:00"}, reminders_on=False)[2][0].text


def test_the_brief_is_set_only_by_the_button_and_a_passed_time_starts_tomorrow():
    helper, tasks, replies = assistant({"time": "8"}, tool="set_brief")
    assert tasks.config["brief_time"] is None and replies[0].buttons[0][1] == "t:brief:0800"
    assert "از فردا" in helper.press(1, "t:brief:0800")
    assert tasks.config["brief_time"] == "08:00" and tasks.config["last_brief"] == NOW.date()
    assert "از امروز" in helper.press(1, "t:brief:2100") and tasks.config["last_brief"] is None
    helper.press(1, "t:brief:off")
    assert tasks.config["brief_time"] is None


def row(remind_at):
    return {"id": 1, "title": "زنگ", "due": remind_at.date(), "status": "open", "remind_at": remind_at}


def test_a_reminder_is_sent_once_and_retried_after_a_failed_send():
    tasks, sent = TimerTasks([row(NOW - timedelta(minutes=1))]), []

    def fail(chat_id, reply, target=None):
        raise RuntimeError("telegram down")

    assert Scheduler(tasks, fail, OWNER, now=lambda: NOW).run()["reminders"] == 0
    timer = Scheduler(tasks, lambda c, r, t=None: sent.append(r), OWNER, now=lambda: NOW)
    assert timer.run()["reminders"] == 1 and timer.run()["reminders"] == 0
    assert isinstance(sent[0][0], Outgoing) and sent[0][0].buttons == [("✅ انجام شد", "t:done:1")]
    assert "دیر رسید" not in sent[0][0].text


def test_the_brief_goes_out_once_a_day_inside_its_window():
    sent = []
    tasks = TimerTasks(brief="13:00")
    timer = Scheduler(tasks, lambda c, r, t=None: sent.append(r), OWNER, now=lambda: NOW)
    assert timer.run()["brief"] and not timer.run()["brief"] and "صبح بخیر" in sent[0]
    for wanted in ("15:00", "08:00", None):  # not yet, long past, off
        tasks = TimerTasks(brief=wanted)
        assert not Scheduler(tasks, lambda c, r, t=None: sent.append(r), OWNER, now=lambda: NOW).run()["brief"]
    assert len(sent) == 1


def test_the_timer_endpoint_needs_its_own_secret(monkeypatch):
    ran = []
    deps = webhook.Deps(owner_id=OWNER, webhook_secret=SECRET, store=FakeStore(), send=None, respond=None,
                        tick=lambda: ran.append(1) or {"reminders": 0}, tick_secret="t" * 32)
    monkeypatch.setattr(app, "_deps_factory", lambda: (deps, []))
    for header, status in (("wrong", "403"), (SECRET, "403"), ("t" * 32, "200")):
        seen = {}
        environ = {"REQUEST_METHOD": "POST", "PATH_INFO": "/api/tick", "CONTENT_LENGTH": "2",
                   "wsgi.input": io.BytesIO(b"{}"), "HTTP_X_TICK_SECRET": header}
        app.app(environ, lambda s, h: seen.update(status=s))
        assert seen["status"].startswith(status)
    assert ran == [1]


def test_a_bad_tick_secret_turns_reminders_off_without_breaking_the_bot():
    assert not Settings.from_env({"TICK_SECRET": "short"}).reminders_enabled
    assert Settings.from_env({"TICK_SECRET": "a" * 32}).reminders_enabled
    assert not any("TICK" in p for p in Settings.from_env({"TICK_SECRET": "short"}).problems())


def test_store_claims_with_filters_and_utc_times():
    server = StubServer(lambda m, p, h, b: (200, b"[]") if m != "POST" else (201, b""))
    try:
        store = TaskStore(RestClient(server.url, "k"))
        store.due_reminders(9, NOW)
        store.claim_reminder(9, 4, NOW)
        store.claim_brief(9, date(2026, 12, 27))
        store.touch_tick(9, NOW)
        paths = [r[1] for r in server.requests]
        assert "remind_at=lte.2026-12-27T10:30:00Z" in paths[0] and paths[1].endswith("&reminded_at=is.null")
        assert "or=(last_brief.is.null,last_brief.lt.2026-12-27)" in paths[2]
        assert "on_conflict=chat_id" in paths[3] and "merge-duplicates" in server.requests[3][2]["Prefer"]
        assert json.loads(server.requests[3][3]) == {"chat_id": 9, "last_tick": "2026-12-27T10:30:00Z"}
    finally:
        server.close()
