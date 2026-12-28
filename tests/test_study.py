"""Study plans: days chosen by code, saved together only after the button."""
from datetime import timedelta

import pytest

from core import study
from core.assistant import BUTTON_STALE, TaskAssistant
from services.supabase_rest import RestClient
from services.tasks import TaskStore
from tests.fakes import ScriptedLLM, StubServer, ask, tool_call
from tests.test_reminders import NOW, TimerTasks

TODAY = NOW.date()


def day(n):
    return TODAY + timedelta(days=n)


def test_sessions_are_spread_up_to_the_day_before_the_exam():
    assert study.spread(3, TODAY, day(9), False) == [day(1), day(5), day(8)]
    assert study.spread(1, TODAY, day(9), False) == [day(8)]
    assert study.spread(4, TODAY, day(3), False) == [day(1), day(1), day(2), day(2)]
    assert study.spread(2, TODAY, day(1), False) == [day(0), day(0)]
    with pytest.raises(ValueError):
        study.spread(2, TODAY, TODAY, False)
    for bad in ([], "x", ["a"] * (study.MAX_SESSIONS + 1)):
        with pytest.raises(ValueError):
            study.session_titles("ریاضی", bad)


def plan(tasks, at=NOW, **arguments):
    arguments = {"subject": "ریاضی", "sessions": ["حد", "مشتق"], "exam_due": day(5).isoformat(), **arguments}
    made = TaskAssistant(ScriptedLLM([ask(tool_call("study_plan", arguments))]), tasks, max_output_tokens=10,
                         today=lambda: TODAY, now=lambda: at)
    return made, made.handle(1, "x", [])[0][0]


def test_a_plan_is_saved_as_a_whole_only_after_the_button_and_can_be_removed():
    tasks = TimerTasks()
    made, first = plan(tasks)
    made, proposal = plan(tasks, NOW + timedelta(seconds=1), remind_time="18:00")  # replaces the unconfirmed one
    assert "حد" in proposal.text and "18:00" in proposal.text
    assert made.press(1, first.buttons[0][1]) == BUTTON_STALE
    assert "3 مورد" in made.press(1, proposal.buttons[0][1])
    saved = [r for r in tasks.rows.values() if r["status"] == "open"]
    assert [r["due"] for r in saved] == [day(1), day(4), day(5)] and saved[0]["remind_at"].hour == 18
    remove = TaskAssistant(ScriptedLLM([ask(tool_call("delete_plan", {"id": saved[0]["id"]}))]), tasks,
                           max_output_tokens=10, today=lambda: TODAY, now=lambda: NOW)
    question = remove.handle(1, "x", [])[0][0]
    assert "2 مورد" in remove.press(1, question.buttons[0][1])
    assert [r["title"] for r in tasks.rows.values() if r["status"] == "open"] == ["امتحان ریاضی"]


def test_a_plan_without_an_exam_date_saves_nothing():
    tasks = TimerTasks()
    _, reply = plan(tasks, exam_due=None)
    assert tasks.rows == {} and "تاریخ امتحان" in reply


def test_plan_changes_are_filtered_by_chat_status_and_plan():
    server = StubServer(lambda m, p, h, b: (200, b"[]"))
    try:
        store = TaskStore(RestClient(server.url, "k"))
        store.confirm_plan(9, 5)
        store.discard_plan(9)
        assert server.requests[0][1] == "/rest/v1/agent_tasks?chat_id=eq.9&status=eq.pending&plan=eq.5"
        assert server.requests[1][1].endswith("status=eq.pending&plan=not.is.null")
    finally:
        server.close()
