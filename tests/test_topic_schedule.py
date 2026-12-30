"""Followed topics with their own time: computed by code, changed only by a button, sent on their rhythm."""
from datetime import timedelta

from core import topics
from core.assistant import TaskAssistant, parse_time
from core.scheduler import Scheduler
from core.web import with_links
from tests.fakes import OWNER, ScriptedLLM, ask, tool_call
from tests.test_reminders import NOW, TimerTasks
from tests.test_topics import Web
from tests.test_web import RESULT

TODAY = NOW.date()  # Sunday, 14:00


def test_the_schedule_is_computed_by_code():
    read = lambda **a: topics.read_schedule(a, NOW, parse_time)
    assert read(time="22:00", every_days=2) == {"at_time": "22:00", "every_days": 2, "next_due": TODAY}
    assert read(time="8")["next_due"] == TODAY + timedelta(days=1)
    friday = read(time="10:00", weekday="friday")
    assert friday["next_due"].weekday() == 4 and friday["every_days"] == 7
    assert read() == {"at_time": None, "every_days": 1, "next_due": None}
    for bad in ({"every_days": 7}, {"time": "10:00", "every_days": 90}, {"weekday": "x", "time": "1"}):
        try:
            read(**bad)
        except ValueError:
            continue
        raise AssertionError(bad)
    late = friday["next_due"] + timedelta(days=1)
    assert topics.following_day(friday["next_due"], late, 7) == friday["next_due"] + timedelta(days=7)


def make(tasks, *calls):
    return TaskAssistant(ScriptedLLM([ask(*calls)]), tasks, max_output_tokens=10, today=lambda: TODAY,
                         now=lambda: NOW, web=Web())


def followed(tasks, **arguments):
    made = make(tasks, tool_call("follow_topic", {"title": "فوتبال", "query": "football", **arguments}))
    proposal = made.handle(1, "x", [])[0][0]
    made.press(1, proposal.buttons[0][1])
    return made, proposal


def test_a_change_of_time_needs_the_button():
    tasks = TimerTasks()
    followed(tasks)
    made = make(tasks, tool_call("schedule_topic", {"id": 1, "time": "22:00", "every_days": 2}))
    proposal = made.handle(1, "x", [])[0][0]
    assert not tasks.followed[1].get("at_time") and "یه روز در میون" in proposal.text
    data = proposal.buttons[0][1]
    assert len(data.encode()) <= 64 and "عوض شد" in made.press(1, data)
    assert tasks.followed[1]["at_time"] == "22:00" and "22:00" in made.listing(1)


def test_a_timed_topic_is_sent_without_the_brief_and_moves_to_its_next_day():
    tasks = TimerTasks()
    made, proposal = followed(tasks, time="15:00", every_days=2)
    assert "15:00" in proposal.text and "خاموشه" not in proposal.text
    sent = []

    def run(at):
        return Scheduler(tasks, lambda c, r, t=None: sent.append(r), OWNER, now=lambda: at, news=made.topic_news,
                         remember=made.remember_links).run()["topic"]

    assert not run(NOW) and run(NOW + timedelta(hours=1))
    assert tasks.followed[1]["next_due"] == TODAY + timedelta(days=2)
    assert not run(NOW + timedelta(days=1, hours=1)) and run(NOW + timedelta(days=2, hours=1))
    assert len(sent) == 2


def test_a_grouped_citation_gets_links():
    results = [dict(RESULT, url=f"https://s{n}.com/x") for n in (1, 2)]
    out = with_links("خلاصه [1, 2].", results)
    assert "[" not in out.split("\n")[0] and "s1.com" in out and "s2.com" in out
