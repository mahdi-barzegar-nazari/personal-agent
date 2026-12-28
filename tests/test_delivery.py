"""Where reminders go: defaults per kind, a choice per item, the settings buttons and the fallback."""
import pytest

from core import delivery
from core.assistant import TaskAssistant
from core.outgoing import Outgoing
from core.scheduler import Scheduler
from tests.fakes import OWNER, ScriptedLLM, ask, tool_call
from tests.test_reminders import NOW, TimerTasks


class Tasks(TimerTasks):
    def set_delivery(self, chat_id, kind, value):
        self.config[f"send_{kind}"] = value

    def set_send_to(self, chat_id, task_id, door):
        row = self.rows.get(task_id)
        if row and row["status"] == "open":
            row["send_to"] = door
            return row
        return None


def test_defaults_last_used_and_the_items_own_choice():
    assert delivery.resolve("once", None, {}) == "both"
    assert delivery.resolve("repeat", None, {"last_door": "bale"}) == "bale"
    assert delivery.resolve("repeat", None, {}) == "both"
    assert delivery.resolve("once", "telegram", {"send_once": "bale"}) == "telegram"
    assert delivery.resolve("brief", None, {"send_brief": "nonsense"}) == "both"


def test_one_door_falls_back_to_the_other_and_both_tries_all():
    used = []

    def ok(name):
        return lambda: used.append(name)

    def broken():
        raise RuntimeError("down")

    delivery.deliver("bale", {"telegram": ok("t"), "bale": ok("b")})
    assert used == ["b"]
    used.clear()
    delivery.deliver("bale", {"telegram": ok("t"), "bale": broken})
    delivery.deliver("both", {"telegram": ok("t"), "bale": ok("b")})
    delivery.deliver("bale", {"telegram": ok("t")})
    assert used == ["t", "t", "b", "t"]
    with pytest.raises(RuntimeError):
        delivery.deliver("both", {"telegram": broken, "bale": broken})


def assistant(tasks, *calls, door="telegram"):
    return TaskAssistant(ScriptedLLM([ask(*calls)] if calls else []), tasks, max_output_tokens=10,
                         today=lambda: NOW.date(), now=lambda: NOW, bale_ready=True, door=lambda: door)


REMINDER = {"title": "آب", "remind_time": "17:00"}


def test_the_place_can_be_picked_while_confirming():
    tasks = Tasks()
    made = assistant(tasks, tool_call("add_task", REMINDER))
    proposal = made.handle(1, "x", [])[0][0]
    assert "📨 هر دو" in proposal.text and proposal.rows[0][1][1] == "t:addbale:1"
    pressed = made.press(1, "t:addbale:1")
    assert "فقط بله" in pressed and "/tasks" in pressed
    assert tasks.rows[1]["status"] == "open" and tasks.rows[1]["send_to"] == "bale"


def test_where_i_saved_it_is_remembered_on_the_item():
    tasks = Tasks()
    tasks.config["send_once"] = "origin"
    assistant(tasks, tool_call("add_task", REMINDER), door="bale").handle(1, "x", [])
    assert tasks.rows[1]["send_to"] == "bale"


def test_the_settings_buttons_cycle_and_stay():
    tasks = Tasks()
    made = assistant(tasks)
    panel = made.delivery_panel(1)
    assert len(panel.rows) == 3
    after = made.press(1, "t:send:once")
    assert isinstance(after, Outgoing) and tasks.config["send_once"] == "last" and len(after.rows) == 3


def test_the_scheduler_sends_each_kind_to_its_place():
    row = {"id": 1, "title": "آب", "status": "open", "remind_at": NOW, "due": NOW.date()}
    tasks, sent = Tasks([row], brief="13:00"), []
    tasks.config.update(last_door="bale", send_brief="telegram")
    tasks.rows[2] = dict(row, id=2, repeat_minutes=120)

    def move(chat_id, task_id, old, new):
        tasks.rows[task_id]["remind_at"] = new
        return tasks.rows[task_id]

    tasks.move_reminder = move
    Scheduler(tasks, lambda c, r, t: sent.append(t), OWNER, now=lambda: NOW).run()
    assert sent == ["both", "bale", "telegram"]
