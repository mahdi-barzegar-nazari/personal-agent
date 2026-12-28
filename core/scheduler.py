"""What happens on each timer tick (Supabase Cron calls the app every minute). Timing is all code; the only model call
is the optional advice under the morning brief.

A reminder or brief is claimed in the database BEFORE it is sent, so two overlapping ticks cannot send it twice; if
sending fails the claim is undone and the next tick tries again.
"""
import logging
from datetime import datetime, timezone

from core import delivery, repeat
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
    def __init__(self, tasks, send, owner_id: int, now=lambda: datetime.now(TEHRAN), advise=None, news=None,
                 remember=None):
        self.tasks, self.send, self.owner_id, self.now = tasks, send, owner_id, now
        self.advise, self.news, self.remember = advise, news, remember

    def run(self) -> dict:
        now = self.now().astimezone(TEHRAN)
        self.tasks.touch_tick(self.owner_id, now.astimezone(timezone.utc))
        reminders, brief = self._reminders(now), self._brief(now)
        # one followed topic per tick: it keeps each call short and inside the model's per-minute limit
        topic = False if brief or not self.news else self._topic(now)
        return {"reminders": reminders, "brief": brief, "topic": topic}

    def _reminders(self, now: datetime) -> int:
        sent = 0
        settings = None
        for task in self.tasks.due_reminders(self.owner_id, now.astimezone(timezone.utc)):
            settings = settings if settings is not None else self.tasks.settings(self.owner_id)
            sent += self._remind(task, now, settings)
        return sent

    def _remind(self, task: dict, now: datetime, settings: dict) -> int:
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
            target = delivery.resolve("repeat" if every else "once", claimed.get("send_to"), settings)
            self.send(self.owner_id, [Outgoing(text, [button])], target)
            return 1
        except Exception as exc:
            log.error("Could not send a reminder (%s: %s)", type(exc).__name__, exc)
            if every:
                self.tasks.move_reminder(self.owner_id, task["id"], following, at)
            else:
                self.tasks.release_reminder(self.owner_id, task["id"])
            return 0

    def _in_brief_window(self, wanted, now: datetime) -> bool:
        return bool(wanted) and 0 <= now.hour * 60 + now.minute - _minutes(wanted) <= BRIEF_WINDOW_MINUTES

    def _topic(self, now: datetime) -> bool:
        try:
            settings = self.tasks.settings(self.owner_id)
            if not self._in_brief_window(settings.get("brief_time"), now):
                return False
            target = delivery.resolve("brief", None, settings)
            today = now.date()
            for topic in self.tasks.topics(self.owner_id):
                if topic["last_sent"] and topic["last_sent"] >= today:
                    continue
                if not self.tasks.claim_topic(self.owner_id, topic["id"], today):
                    continue
                # claimed for today whatever happens: retrying every minute would burn search credits
                try:
                    message, links = self.news(topic)
                    self.send(self.owner_id, message, target)
                    self.remember(self.owner_id, topic, links)
                except Exception as exc:
                    log.error("No news for a topic (%s: %s)", type(exc).__name__, exc)
                    self.send(self.owner_id, f"⚠️ خبر «{topic['title']}» امروز آماده نشد. بگو «خبر موضوع‌هام» تا دوباره امتحان کنم.", target)
                return True
        except Exception as exc:
            log.error("Topics failed on this tick (%s: %s)", type(exc).__name__, exc)
        return False

    def _brief(self, now: datetime) -> bool:
        settings = self.tasks.settings(self.owner_id)
        wanted, today = settings.get("brief_time"), now.date()
        if not wanted:
            return False
        if not self._in_brief_window(wanted, now):
            return False
        if not self.tasks.claim_brief(self.owner_id, today):
            return False
        try:
            tasks = self.tasks.open_tasks(self.owner_id)
            body = list_text(tasks, today) if tasks else NOTHING_TODAY
            advice = self.advise(body) if tasks and self.advise else ""
            self.send(self.owner_id, "☀️ صبح بخیر\n\n" + (f"{advice}\n\n{body}" if advice else body),
                      delivery.resolve("brief", None, settings))
            return True
        except Exception as exc:
            log.error("Could not send the morning brief (%s: %s)", type(exc).__name__, exc)
            self.tasks.release_brief(self.owner_id, settings.get("last_brief"))
            return False
