"""Conversation memory and a daily message counter, both kept in Supabase (Vercel keeps nothing between requests)."""
import json
from datetime import datetime, timedelta, timezone

from services.supabase_rest import RestClient, StoreError

MESSAGES = "agent_messages"
USAGE = "agent_usage"


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


class Memory:
    def __init__(self, rest: RestClient):
        self.rest = rest

    def recent(self, chat_id: int, limit: int) -> list:
        """Last `limit` messages, oldest first, as [{"role":..., "content":...}]."""
        if limit <= 0:
            return []
        path = (f"/{MESSAGES}?select=role,content&chat_id=eq.{int(chat_id)}"
                f"&order=created_at.desc&limit={int(limit)}")
        status, text = self.rest.request("GET", path, prefer=None)
        if status != 200:
            raise StoreError(f"HTTP {status}: {text}")
        try:
            rows = json.loads(text)
        except ValueError:
            raise StoreError("unreadable answer from the database") from None
        return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)
                if isinstance(r, dict) and r.get("role") in ("user", "assistant") and isinstance(r.get("content"), str)]

    def append_pair(self, chat_id: int, user_text: str, assistant_text: str) -> None:
        now = datetime.now(timezone.utc)
        rows = [  # explicit timestamps: rows of one insert would otherwise share the same now()
            {"chat_id": int(chat_id), "role": "user", "content": user_text, "created_at": now.isoformat()},
            {"chat_id": int(chat_id), "role": "assistant", "content": assistant_text,
             "created_at": (now + timedelta(milliseconds=1)).isoformat()},
        ]
        status, text = self.rest.request("POST", f"/{MESSAGES}", rows)
        if status not in (200, 201, 204):
            raise StoreError(f"HTTP {status}: {text}")

    def clear(self, chat_id: int) -> None:
        status, text = self.rest.request("DELETE", f"/{MESSAGES}?chat_id=eq.{int(chat_id)}")
        if status not in (200, 204):
            raise StoreError(f"HTTP {status}: {text}")


class Usage:
    def __init__(self, rest: RestClient):
        self.rest = rest

    def bump(self, chat_id: int) -> int:
        """Count one more model call for today (UTC) and return today's total. Atomic, done inside the database."""
        status, text = self.rest.request("POST", "/rpc/agent_bump_usage",
                                         {"p_day": _today(), "p_chat": int(chat_id)}, prefer=None)
        if status != 200:
            raise StoreError(f"HTTP {status}: {text}")
        try:
            return int(json.loads(text))
        except (ValueError, TypeError):
            raise StoreError("unreadable counter value") from None

    def today(self, chat_id: int) -> int:
        path = f"/{USAGE}?select=count&day=eq.{_today()}&chat_id=eq.{int(chat_id)}"
        status, text = self.rest.request("GET", path, prefer=None)
        if status != 200:
            raise StoreError(f"HTTP {status}: {text}")
        try:
            rows = json.loads(text)
            return int(rows[0]["count"]) if rows else 0
        except (ValueError, TypeError, KeyError, IndexError):
            raise StoreError("unreadable counter value") from None
