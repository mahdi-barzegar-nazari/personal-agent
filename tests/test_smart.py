"""Editing, repeating reminders, searching from plain chat and the friendlier wording."""
from datetime import datetime, timedelta

from core import repeat
from core.agent import AgentResult
from core.assistant import OLD_WAS_GONE, SEARCH_OFF, TaskAssistant, task_line
from core.repeat import TEHRAN
from core.scheduler import Scheduler
from tests.fakes import OWNER, ScriptedLLM, ask, say, tool_call
from tests.test_reminders import NOW, TimerTasks


def helper(tasks, *calls, **options):
    llm = ScriptedLLM([ask(*calls)])
    made = TaskAssistant(llm, tasks, max_output_tokens=10, today=lambda: NOW.date(), now=lambda: NOW, **options)
    return made, made.handle(1, "x", [])[0]


def quiz():
    day = NOW.date() + timedelta(days=4)
    return {"id": 1, "title": "کوییز", "due": day, "status": "open",
            "remind_at": datetime(day.year, day.month, day.day, 9, 0, tzinfo=TEHRAN)}


def test_an_edit_replaces_the_task_only_after_the_button_and_moves_its_reminder():
    tasks = TimerTasks([quiz()])
    made, replies = helper(tasks, tool_call("update_task", {"id": 1, "due": "2027-01-02"}))
    assert tasks.rows[1]["status"] == "open" and tasks.rows[1]["due"] == NOW.date() + timedelta(days=4)
    assert replies[0].buttons[0][1] == "t:edit:2" and "09:00" in replies[0].text
    assert "عوض شد" in made.press(1, "t:edit:2")
    assert tasks.rows[1]["status"] == "gone" and tasks.rows[2]["status"] == "open"
    assert tasks.rows[2]["remind_at"] == datetime(2027, 1, 2, 9, 0, tzinfo=TEHRAN)
    assert OLD_WAS_GONE not in made.press(1, "t:edit:2")  # stale button: nothing more happens


def test_renaming_a_task_whose_reminder_was_sent_does_not_send_it_again():
    old = dict(quiz(), remind_at=NOW - timedelta(hours=1), reminded_at=NOW - timedelta(hours=1), due=NOW.date())
    tasks = TimerTasks([old])
    made, _ = helper(tasks, tool_call("update_task", {"id": 1, "title": "کوییز فیزیک"}))
    made.press(1, "t:edit:2")
    assert tasks.rows[2].get("reminded_at")


def test_repeats_skip_the_night_and_need_sane_values():
    tasks = TimerTasks()
    helper(tasks, tool_call("add_task", {"title": "آب", "repeat_minutes": 120, "message": "وقت آبه 💧"}))
    assert tasks.rows[1]["remind_at"] == NOW + timedelta(hours=2) and tasks.rows[1]["note"] == "وقت آبه 💧"
    late = NOW.replace(hour=22)
    assert repeat.next_time(late, 120, False, late) == (NOW + timedelta(days=1)).replace(hour=8)
    assert repeat.next_time(late, 120, True, late) == late + timedelta(hours=2)
    assert repeat.next_time(NOW - timedelta(days=3), repeat.DAY, False, NOW) == NOW + timedelta(days=1)
    for bad in ({"title": "x", "repeat_minutes": 1}, {"title": "x", "repeat_minutes": repeat.DAY}):
        tasks = TimerTasks()
        _, replies = helper(tasks, tool_call("add_task", bad))
        assert tasks.rows == {} and isinstance(replies[0], str)


def test_a_repeating_reminder_moves_on_and_offers_to_stop():
    task = {"id": 1, "title": "آب", "note": "وقت آبه", "due": NOW.date(), "status": "open",
            "remind_at": NOW, "repeat_minutes": 120}
    tasks, sent = TimerTasks([task]), []
    timer = Scheduler(tasks, lambda c, r, t=None: sent.append(r), OWNER, now=lambda: NOW)
    assert timer.run()["reminders"] == 1 and timer.run()["reminders"] == 0
    assert tasks.rows[1]["remind_at"] == NOW + timedelta(hours=2)
    assert sent[0][0].text == "⏰ وقت آبه\nلیست: /tasks" and sent[0][0].buttons[0][1] == "t:del:1"


def test_a_finished_task_still_shows_its_time():
    task = dict(quiz(), reminded_at=NOW)
    assert "⏰ 09:00" in task_line(task, NOW.date())


def test_plain_chat_searches_without_a_command():
    class Web:
        questions = []

        def run(self, question):
            self.questions.append(question)
            return AgentResult("جواب با منبع", "جواب", True)

    web = Web()
    _, replies = helper(TimerTasks(), tool_call("web_search", {"question": "قیمت یورو امروز"}),
                        tool_call("web_search", {"question": "دوباره"}, "c2"), web=web)
    assert replies == ["جواب با منبع"] and web.questions == ["قیمت یورو امروز"]
    assert helper(TimerTasks(), tool_call("web_search", {"question": "x"}))[1] == [SEARCH_OFF]


def test_the_brief_is_written_by_code_and_marks_a_passed_time():
    early = {"id": 1, "title": "تست", "due": NOW.date(), "status": "open", "remind_at": NOW.replace(hour=5),
             "reminded_at": NOW.replace(hour=5)}
    later = {"id": 2, "title": "کلاس", "due": NOW.date(), "status": "open"}
    tasks, sent = TimerTasks([early, later], brief="13:00"), []
    Scheduler(tasks, lambda c, r, t=None: sent.append(r), OWNER, now=lambda: NOW).run()
    assert "امروز 2 کار داری" in sent[0] and "1 کار از وقتش گذشته" in sent[0] and "بعدی: «کلاس»" in sent[0]
    assert "05:00 (ساعتش گذشته)" in sent[0]
    assert "ساعتش گذشته" not in task_line(early, NOW.date())  # not on a task that was just finished

def test_editing_a_row_as_the_database_returns_it():
    import json
    from services.supabase_rest import RestClient
    from services.tasks import TaskStore
    from tests.fakes import StubServer

    row = {"id": 1, "title": "آب", "due": "2026-12-27", "remind_at": "2026-12-27T09:00:00+00:00",
           "reminded_at": "2026-12-27T09:00:05.123456+00:00", "note": None, "repeat_minutes": None,
           "repeat_night": False, "replaces": None}

    def responder(method, path, headers, body):
        if "agent_settings" in path:
            return 200, b"[]"
        if "status=eq.pending" in path and method == "GET":
            return 200, b"[]"
        return (200 if method == "GET" else 201), json.dumps([row if method == "GET" else {"id": 2}]).encode()

    server = StubServer(responder)
    try:
        llm = ScriptedLLM([ask(tool_call("update_task", {"id": 1, "title": "آب خوردن"}))])
        made = TaskAssistant(llm, TaskStore(RestClient(server.url, "k")), max_output_tokens=10,
                             today=lambda: NOW.date(), now=lambda: NOW)
        replies = made.handle(1, "x", [])[0]
        saved = json.loads(server.requests[-1][3])
        assert replies[0].buttons[0][1] == "t:edit:2" and saved["replaces"] == 1
        assert saved["reminded_at"].startswith("2026-12-27T09:00:05") and saved["remind_at"] == "2026-12-27T09:00:00Z"
    finally:
        server.close()


def propose(tasks, script):
    made = TaskAssistant(ScriptedLLM(script), tasks, max_output_tokens=10, today=lambda: NOW.date(), now=lambda: NOW)
    return made, lambda: made.handle(1, "x", [])[0]


QUIZ = {"title": "کوییز فیزیک", "due": "2027-01-02", "remind_time": "9:00"}


def test_asking_again_before_confirming_gives_a_fresh_button_and_no_duplicate():
    tasks = TimerTasks()
    made, send = propose(tasks, [ask(tool_call("add_task", QUIZ)), ask(tool_call("add_task", QUIZ))])
    first, second = send()[0], send()[0]
    assert first.buttons != second.buttons and tasks.rows[1]["status"] == "gone"
    assert "ثبت شد" in made.press(1, second.buttons[0][1])
    assert [r["status"] for r in tasks.rows.values()].count("open") == 1


def test_an_unconfirmed_proposal_can_be_changed_or_dropped():
    tasks = TimerTasks()
    made, send = propose(tasks, [ask(tool_call("add_task", QUIZ)),
                                 ask(tool_call("update_task", {"id": 1, "due": "2027-01-04"}))])
    send()
    changed = send()[0]
    assert changed.buttons[0][1] == "t:add:2" and tasks.rows[1]["status"] == "gone"
    assert tasks.rows[2]["remind_at"] == datetime(2027, 1, 4, 9, 0, tzinfo=TEHRAN)
    _, drop = propose(tasks, [ask(tool_call("delete_task", {"id": 2}))])
    assert "ثبت نشده بود" in drop()[0] and tasks.rows[2]["status"] == "gone"


def test_an_unconfirmed_task_described_as_listed_is_corrected():
    tasks = TimerTasks()
    _, send = propose(tasks, [ask(tool_call("add_task", QUIZ)), say("«کوییز فیزیک» تو لیستت هست.")])
    send()
    assert "هنوز تأیید نشده" in send()
