"""The owner's tasks in Supabase. Every change is filtered by chat and current status, so a button pressed twice (or
an old button) changes nothing the second time."""
import json
from datetime import date, datetime, timezone

from services.supabase_rest import RestClient, StoreError

TASKS = "agent_tasks"
RETURN = "return=representation"


class TaskStore:
    def __init__(self, rest: RestClient):
        self.rest = rest

    def _rows(self, method: str, path: str, payload=None) -> list:
        status, text = self.rest.request(method, path, payload, prefer=None if method == "GET" else RETURN)
        if status not in (200, 201):
            raise StoreError(f"HTTP {status}: {text}")
        try:
            rows = json.loads(text)
            return [dict(row, due=date.fromisoformat(row["due"]) if row.get("due") else None) for row in rows]
        except (ValueError, TypeError, KeyError):
            raise StoreError("unreadable answer from the database") from None

    def _match(self, chat_id: int, task_id: int, status: str) -> str:
        return f"/{TASKS}?id=eq.{int(task_id)}&chat_id=eq.{int(chat_id)}&status=eq.{status}"

    def add_pending(self, chat_id: int, title: str, due) -> int:
        row = {"chat_id": int(chat_id), "title": title, "due": due.isoformat() if due else None, "status": "pending"}
        return int(self._rows("POST", f"/{TASKS}", row)[0]["id"])

    def open_tasks(self, chat_id: int, limit: int = 100) -> list:
        """Soonest first, undated last."""
        return self._rows("GET", f"/{TASKS}?select=id,title,due&chat_id=eq.{int(chat_id)}&status=eq.open"
                                 f"&order=due.asc.nullslast,id.asc&limit={int(limit)}")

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
