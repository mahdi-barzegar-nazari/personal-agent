"""Settings read from environment variables (Vercel project env vars in production)."""
import re
from dataclasses import dataclass, field
from typing import Mapping, Optional

_SECRET_RE = re.compile(r"^[A-Za-z0-9_-]{16,256}$")  # Telegram's secret_token alphabet and length limits


def _parse_int(raw: str) -> Optional[int]:
    try:
        return int(raw.strip())
    except (ValueError, AttributeError):
        return None


@dataclass(frozen=True)
class Settings:
    # repr=False: secrets must never show up if someone prints or logs this object.
    telegram_token: str = field(default="", repr=False)
    owner_id: Optional[int] = None
    webhook_secret: str = field(default="", repr=False)
    supabase_url: str = ""
    supabase_key: str = field(default="", repr=False)

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "Settings":
        return cls(
            telegram_token=env.get("TELEGRAM_BOT_TOKEN", "").strip(),
            owner_id=_parse_int(env.get("OWNER_TELEGRAM_ID", "")),
            webhook_secret=env.get("WEBHOOK_SECRET", "").strip(),
            supabase_url=env.get("SUPABASE_URL", "").strip().rstrip("/"),
            supabase_key=env.get("SUPABASE_SECRET_KEY", "").strip(),
        )

    def problems(self) -> list:
        """Human-readable configuration errors. Names only, never secret values."""
        found = []
        if not self.telegram_token:
            found.append("TELEGRAM_BOT_TOKEN is not set.")
        if self.owner_id is None:
            found.append("OWNER_TELEGRAM_ID is missing or not a number; refusing to run without an owner.")
        if not _SECRET_RE.match(self.webhook_secret):
            found.append("WEBHOOK_SECRET must be 16-256 characters from A-Z a-z 0-9 _ - .")
        if not self.supabase_url.startswith("https://"):
            found.append("SUPABASE_URL must start with https://.")
        if not self.supabase_key:
            found.append("SUPABASE_SECRET_KEY is not set.")
        return found
