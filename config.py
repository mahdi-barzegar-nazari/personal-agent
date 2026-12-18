"""Settings read from environment variables (Render env vars in production, .env locally)."""
from dataclasses import dataclass, field
from typing import Mapping, Optional


def _parse_int(raw: str) -> Optional[int]:
    try:
        return int(raw.strip())
    except (ValueError, AttributeError):
        return None


@dataclass(frozen=True)
class Settings:
    # repr=False: the token must never show up if someone prints or logs this object.
    telegram_token: str = field(default="", repr=False)
    owner_id: Optional[int] = None
    port: int = 8080

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "Settings":
        port = _parse_int(env.get("PORT", "")) or 8080
        return cls(
            telegram_token=env.get("TELEGRAM_BOT_TOKEN", "").strip(),
            owner_id=_parse_int(env.get("OWNER_TELEGRAM_ID", "")),
            port=port,
        )

    def problems(self) -> list:
        """Human-readable configuration errors. Never includes secret values."""
        found = []
        if not self.telegram_token:
            found.append("TELEGRAM_BOT_TOKEN is not set.")
        if self.owner_id is None:
            found.append("OWNER_TELEGRAM_ID is missing or not a number; refusing to start without an owner.")
        return found
