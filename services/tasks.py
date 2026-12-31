"""The owner's tasks in Supabase. Every change is filtered by chat and current status, so a button pressed twice (or
an old button) changes nothing the second time."""
import json
from datetime import date, datetime, timedelta, timezone
from urllib.parse import quote

from services.supabase_rest import RestClient, StoreError

TASKS = "agent_tasks"
SETTINGS = "agent_settings"
TOPICS = "agent_topics"
LINKS = "agent_links"
RETURN = "return=representation"
DETAILS = "note,repeat_minutes,repeat_night,replaces,plan,send_to"


def _utc(moment: datetime) -> str:
    """UTC with a Z, so nothing in a query string needs escaping."""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class TaskStore:
    def __init__(self, rest: RestClient):
        self.rest = rest

    def _rows(self, method: str, path: str, payload=None) -> list:
        status, text = self.rest.request(method, path, payload, prefer=None if method == "GET" else RETURN)
        if status not in (200, 201):
            raise StoreError(f"HTTP {status}: {text}")
        try:
            rows = json.loads(text)
            return [dict(row, due=date.fromisoformat(row["due"]) if row.get("due") else None,
                         **{key: datetime.fromisoformat(row[key]) if row.get(key) else None
                            for key in ("remind_at", "reminded_at")})
                    for row in rows]
        except (ValueError, TypeError, KeyError):
            raise StoreError("unreadable answer from the database") from None

    def _match(self, chat_id: int, task_id: int, status: str) -> str:
        return f"/{TASKS}?id=eq.{int(task_id)}&chat_id=eq.{int(chat_id)}&status=eq.{status}"

    def add_pending(self, chat_id: int, title: str, due, remind_at=None, extra=None) -> int:
        row = {"chat_id": int(chat_id), "title": title, "due": due.isoformat() if due else None, "status": "pending"}
        if remind_at:
            row["remind_at"] = _utc(remind_at)
        row.update(extra or {})
        return int(self._rows("POST", f"/{TASKS}", row)[0]["id"])

    def open_tasks(self, chat_id: int, limit: int = 100) -> list:
        """Soonest first, undated last."""
        return self._rows("GET", f"/{TASKS}?select=id,title,due,remind_at,reminded_at,{DETAILS}&chat_id=eq.{int(chat_id)}&status=eq.open"
                                 f"&order=due.asc.nullslast,id.asc&limit={int(limit)}")

    def pending_tasks(self, chat_id: int) -> list:
        """Proposals of the last day whose button was not pressed. They are NOT in the list."""
        since = _utc(datetime.now(timezone.utc) - timedelta(days=1))
        return self._rows("GET", f"/{TASKS}?select=id,title,due,remind_at,reminded_at,{DETAILS}&chat_id=eq.{int(chat_id)}"
                                 f"&status=eq.pending&plan=is.null&created_at=gte.{since}&order=id.desc&limit=10")

    def confirm(self, chat_id: int, task_id: int):
        rows = self._rows("PATCH", self._match(chat_id, task_id, "pending"), {"status": "open"})
        return rows[0] if rows else None

    def discard(self, chat_id: int, task_id: int):
        rows = self._rows("DELETE", self._match(chat_id, task_id, "pending"))
        return rows[0] if rows else None

    def finish(self, chat_id: int, task_id: int):
        change = {"status": "done", "done_at": datetime.now(timezone.utc).isoformat()}
        rows = self._rows("PATCH", self._match(chat_id, task_id, "open"), change)
        return rows[0] if rows else None

    def remove(self, chat_id: int, task_id: int):
        rows = self._rows("DELETE", self._match(chat_id, task_id, "open"))
        return rows[0] if rows else None

    # ----- study plans: all sessions of one proposal change together -----
    def _plan(self, chat_id: int, plan, status: str) -> str:
        which = "not.is.null" if plan is None else f"eq.{int(plan)}"
        return f"/{TASKS}?chat_id=eq.{int(chat_id)}&status=eq.{status}&plan={which}"

    def confirm_plan(self, chat_id: int, plan: int) -> int:
        return len(self._rows("PATCH", self._plan(chat_id, plan, "pending"), {"status": "open"}))

    def discard_plan(self, chat_id: int, plan=None) -> int:
        """Drops one proposed plan, or every unconfirmed one."""
        return len(self._rows("DELETE", self._plan(chat_id, plan, "pending")))

    def remove_plan(self, chat_id: int, plan: int) -> int:
        sessions = f"&title=like.{quote('📚')}*"  # the exam itself stays in the list
        return len(self._rows("DELETE", self._plan(chat_id, plan, "open") + sessions))

    # ----- reminders -----
    def due_reminders(self, chat_id: int, now: datetime) -> list:
        return self._rows("GET", f"/{TASKS}?select=id,title,due,remind_at,{DETAILS}&chat_id=eq.{int(chat_id)}&status=eq.open"
                                 f"&reminded_at=is.null&remind_at=lte.{_utc(now)}&order=remind_at.asc&limit=10")

    def claim_reminder(self, chat_id: int, task_id: int, now: datetime):
        rows = self._rows("PATCH", self._match(chat_id, task_id, "open") + "&reminded_at=is.null",
                          {"reminded_at": _utc(now)})
        return rows[0] if rows else None

    def release_reminder(self, chat_id: int, task_id: int) -> None:
        self._rows("PATCH", self._match(chat_id, task_id, "open"), {"reminded_at": None})

    def move_reminder(self, chat_id: int, task_id: int, old: datetime, new: datetime):
        """Claims a repeating reminder by moving it to its next time; only the first caller still sees `old`."""
        rows = self._rows("PATCH", self._match(chat_id, task_id, "open") + f"&remind_at=eq.{_utc(old)}",
                          {"remind_at": _utc(new), "due": new.date().isoformat(), "reminded_at": None})
        return rows[0] if rows else None

    # ----- settings (one row per chat) -----
    def settings(self, chat_id: int) -> dict:
        status, text = self.rest.request(
            "GET", f"/{SETTINGS}?select=brief_time,last_brief,last_tick,send_once,send_repeat,send_brief,last_door&chat_id=eq.{int(chat_id)}", prefer=None)
        if status != 200:
            raise StoreError(f"HTTP {status}: {text}")
        try:
            rows = json.loads(text)
            return dict(rows[0]) if rows else {}
        except (ValueError, TypeError):
            raise StoreError("unreadable answer from the database") from None

    def _save_settings(self, chat_id: int, values: dict) -> None:
        status, text = self.rest.request("POST", f"/{SETTINGS}?on_conflict=chat_id", {"chat_id": int(chat_id), **values},
                                         prefer="resolution=merge-duplicates,return=minimal")
        if status not in (200, 201, 204):
            raise StoreError(f"HTTP {status}: {text}")

    def set_delivery(self, chat_id: int, kind: str, value: str) -> None:
        self._save_settings(chat_id, {f"send_{kind}": value})

    def set_last_door(self, chat_id: int, door: str) -> None:
        self._save_settings(chat_id, {"last_door": door})

    def set_send_to(self, chat_id: int, task_id: int, door: str):
        rows = self._rows("PATCH", self._match(chat_id, task_id, "open"), {"send_to": door})
        return rows[0] if rows else None

    def touch_tick(self, chat_id: int, now: datetime) -> None:
        self._save_settings(chat_id, {"last_tick": _utc(now)})

    def set_brief(self, chat_id: int, brief_time, last_brief) -> None:
        self._save_settings(chat_id, {"brief_time": brief_time,
                                      "last_brief": last_brief.isoformat() if last_brief else None})

    def claim_brief(self, chat_id: int, today: date) -> bool:
        status, text = self.rest.request(
            "PATCH", f"/{SETTINGS}?chat_id=eq.{int(chat_id)}&or=(last_brief.is.null,last_brief.lt.{today.isoformat()})",
            {"last_brief": today.isoformat()}, prefer=RETURN)
        if status != 200:
            raise StoreError(f"HTTP {status}: {text}")
        return text.strip() not in ("", "[]")

    def release_brief(self, chat_id: int, previous) -> None:
        self._save_settings(chat_id, {"last_brief": previous})

    # ----- followed topics -----
    def _topic_rows(self, method: str, path: str, payload=None) -> list:
        status, text = self.rest.request(method, path, payload, prefer=None if method == "GET" else RETURN)
        if status not in (200, 201):
            raise StoreError(f"HTTP {status}: {text}")
        try:
            return [dict(row, seen=list(row.get("seen") or []),
                         **{key: date.fromisoformat(row[key]) if row.get(key) else None
                            for key in ("last_sent", "next_due")})
                    for row in json.loads(text)]
        except (ValueError, TypeError, KeyError):
            raise StoreError("unreadable answer from the database") from None

    def _topic(self, chat_id: int, topic_id: int, status: str) -> str:
        return f"/{TOPICS}?id=eq.{int(topic_id)}&chat_id=eq.{int(chat_id)}&status=eq.{status}"

    def topics(self, chat_id: int) -> list:
        return self._topic_rows("GET", f"/{TOPICS}?select=id,title,query,seen,last_sent,at_time,every_days,next_due&chat_id=eq.{int(chat_id)}"
                                       "&status=eq.open&order=id.asc&limit=200")

    @staticmethod
    def _schedule(schedule: dict) -> dict:
        day = schedule["next_due"]
        return {"at_time": schedule["at_time"], "every_days": schedule["every_days"],
                "next_due": day.isoformat() if day else None}

    def set_topic_schedule(self, chat_id: int, topic_id: int, schedule: dict):
        rows = self._topic_rows("PATCH", self._topic(chat_id, topic_id, "open"),
                                {**self._schedule(schedule), "last_sent": None})  # a new time counts from now
        return rows[0] if rows else None

    def add_topic_pending(self, chat_id: int, title: str, query: str, schedule=None) -> int:
        row = {"chat_id": int(chat_id), "title": title, "query": query, "status": "pending"}
        if schedule:
            row.update(self._schedule(schedule))
        return int(self._topic_rows("POST", f"/{TOPICS}", row)[0]["id"])

    def confirm_topic(self, chat_id: int, topic_id: int):
        rows = self._topic_rows("PATCH", self._topic(chat_id, topic_id, "pending"), {"status": "open"})
        return rows[0] if rows else None

    def discard_topic(self, chat_id: int, topic_id: int):
        rows = self._topic_rows("DELETE", self._topic(chat_id, topic_id, "pending"))
        return rows[0] if rows else None

    def remove_topic(self, chat_id: int, topic_id: int):
        rows = self._topic_rows("DELETE", self._topic(chat_id, topic_id, "open"))
        return rows[0] if rows else None

    def claim_topic(self, chat_id: int, topic_id: int, today: date, next_due=None) -> bool:
        path = self._topic(chat_id, topic_id, "open") + f"&or=(last_sent.is.null,last_sent.lt.{today.isoformat()})"
        values = {"last_sent": today.isoformat()}
        if next_due:
            values["next_due"] = next_due.isoformat()
        return bool(self._topic_rows("PATCH", path, values))

    def save_seen(self, chat_id: int, topic_id: int, seen: list) -> None:
        self._topic_rows("PATCH", self._topic(chat_id, topic_id, "open"), {"seen": seen})

    # ----- links shown to the owner -----
    def _links(self, method: str, path: str, payload=None) -> list:
        status, text = self.rest.request(method, path, payload, prefer=None if method == "GET" else RETURN)
        if status not in (200, 201):
            raise StoreError(f"HTTP {status}: {text}")
        try:
            return json.loads(text)
        except (ValueError, TypeError):
            raise StoreError("unreadable answer from the database") from None

    def save_links(self, chat_id: int, urls: list, kind: str = "news") -> list:
        """Ids in the order of the urls. Links older than a month are dropped on the way."""
        now = datetime.now(timezone.utc)
        batch = int(now.timestamp() * 1000)
        rows = [{"chat_id": int(chat_id), "batch": batch, "kind": kind, "url": url} for url in urls]
        saved = self._links("POST", f"/{LINKS}", rows)
        old = _utc(now - timedelta(days=30))
        self.rest.request("DELETE", f"/{LINKS}?chat_id=eq.{int(chat_id)}&created_at=lt.{old}", prefer=None)
        return [int(row["id"]) for row in sorted(saved, key=lambda row: row["id"])]

    def link(self, chat_id: int, link_id: int):
        rows = self._links("GET", f"/{LINKS}?select=url&id=eq.{int(link_id)}&chat_id=eq.{int(chat_id)}")
        return rows[0]["url"] if rows else None

    def latest_links(self, chat_id: int) -> list:
        """The links under the last message that had sources, in their order."""
        rows = self._links("GET", f"/{LINKS}?select=url,batch&chat_id=eq.{int(chat_id)}&kind=eq.news"
                                  "&order=batch.desc,id.asc&limit=20")
        return [row["url"] for row in rows if row["batch"] == rows[0]["batch"]] if rows else []
