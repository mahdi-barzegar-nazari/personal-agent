"""What happens on each timer tick (Supabase Cron calls the app every minute). Timing is all code; the only model call
is the optional advice under the morning brief.

A reminder or brief is claimed in the database BEFORE it is sent, so two overlapping ticks cannot send it twice; if
sending fails the claim is undone and the next tick tries again.
"""
import logging
from datetime import datetime, timezone

from core import repeat
from core.assistant import list_text
from core.outgoing import Outgoing
from core.repeat import TEHRAN

log = logging.getLogger("agent.scheduler")

LATE_MINUTES = 10
BRIEF_WINDOW_MINUTES = 180  # a morning brief is not sent in the evening because the timer was down all day
NOTHING_TODAY = "کار بازی ثبت نشده."


def _minutes(hhmm: str) -> int:
    hours, minutes = hhmm.split(":")
    return int(hours) * 60 + int(minutes)


class Scheduler:
    def __init__(self, tasks, send, owner_id: int, now=lambda: datetime.now(TEHRAN), advise=None):
        self.tasks, self.send, self.owner_id, self.now = tasks, send, owner_id, now
        self.advise = advise

    def run(self) -> dict:
        now = self.now().astimezone(TEHRAN)
        self.tasks.touch_tick(self.owner_id, now.astimezone(timezone.utc))
        return {"reminders": self._reminders(now), "brief": self._brief(now)}

    def _reminders(self, now: datetime) -> int:
        sent = 0
        for task in self.tasks.due_reminders(self.owner_id, now.astimezone(timezone.utc)):
            sent += self._remind(task, now)
        return sent

    def _remind(self, task: dict, now: datetime) -> int:
        at, every = task["remind_at"].astimezone(TEHRAN), task.get("repeat_minutes")
        if every:
            following = repeat.next_time(at, every, bool(task.get("repeat_night")), now)
            claimed = self.tasks.move_reminder(self.owner_id, task["id"], at, following)
            button = ("🛑 دیگه نفرست", f"t:del:{task['id']}")
        else:
            claimed = self.tasks.claim_reminder(self.owner_id, task["id"], now.astimezone(timezone.utc))
            button = ("✅ انجام شد", f"t:done:{task['id']}")
        if claimed is None:
            return 0
        text = f"⏰ {claimed['note']}" if claimed.get("note") else f"⏰ یادآوری\n{claimed['title']}"
        if (now - at).total_seconds() > LATE_MINUTES * 60:
            text += f"\n(دیر رسید؛ قرار بود {at:%H:%M} بیاد)"
        try:
            self.send(self.owner_id, [Outgoing(text, [button])])
            return 1
        except Exception as exc:
            log.error("Could not send a reminder (%s: %s)", type(exc).__name__, exc)
            if every:
                self.tasks.move_reminder(self.owner_id, task["id"], following, at)
            else:
                self.tasks.release_reminder(self.owner_id, task["id"])
            return 0

    def _brief(self, now: datetime) -> bool:
        settings = self.tasks.settings(self.owner_id)
        wanted, today = settings.get("brief_time"), now.date()
        if not wanted:
            return False
        behind = now.hour * 60 + now.minute - _minutes(wanted)
        if not 0 <= behind <= BRIEF_WINDOW_MINUTES:
            return False
        if not self.tasks.claim_brief(self.owner_id, today):
            return False
        try:
            tasks = self.tasks.open_tasks(self.owner_id)
            body = list_text(tasks, today) if tasks else NOTHING_TODAY
            advice = self.advise(body) if tasks and self.advise else ""
            self.send(self.owner_id, "☀️ صبح بخیر\n\n" + (f"{advice}\n\n{body}" if advice else body))
            return True
        except Exception as exc:
            log.error("Could not send the morning brief (%s: %s)", type(exc).__name__, exc)
            self.tasks.release_brief(self.owner_id, settings.get("last_brief"))
            return False
