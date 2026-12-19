"""Settings read from environment variables (Vercel project env vars in production)."""
import re
from dataclasses import dataclass, field
from typing import Mapping, Optional

_SECRET_RE = re.compile(r"^[A-Za-z0-9_-]{16,256}$")  # Telegram's secret_token alphabet and length limits
# llama-3.3-70b-versatile was retired by Groq on 2026-08-16. Models are tried in this order.
DEFAULT_MODELS = ("openai/gpt-oss-120b", "openai/gpt-oss-20b")


def _parse_int(raw: str) -> Optional[int]:
    try:
        return int(raw.strip())
    except (ValueError, AttributeError):
        return None


def _env_int(env: Mapping[str, str], name: str, default: int, low: int, high: int) -> int:
    value = _parse_int(env.get(name, ""))
    if value is None or not (low <= value <= high):
        return default
    return value


def parse_keys(*values) -> tuple:
    """Comma-separated key lists -> de-duplicated tuple; the order written is the rotation order."""
    keys = []
    for value in values:
        for item in (value or "").split(","):
            key = item.strip()
            if key and key not in keys:
                keys.append(key)
    return tuple(keys)


@dataclass(frozen=True)
class Settings:
    # repr=False: secrets must never show up if someone prints or logs this object.
    telegram_token: str = field(default="", repr=False)
    owner_id: Optional[int] = None
    webhook_secret: str = field(default="", repr=False)
    supabase_url: str = ""
    supabase_key: str = field(default="", repr=False)
    groq_keys: tuple = field(default=(), repr=False)
    groq_models: tuple = DEFAULT_MODELS
    max_output_tokens: int = 1000
    history_messages: int = 10
    daily_limit: int = 2000  # hard safety net, far above normal personal use
    daily_warn: int = 400    # soft threshold: only adds a warning line, never blocks

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "Settings":
        return cls(
            telegram_token=env.get("TELEGRAM_BOT_TOKEN", "").strip(),
            owner_id=_parse_int(env.get("OWNER_TELEGRAM_ID", "")),
            webhook_secret=env.get("WEBHOOK_SECRET", "").strip(),
            supabase_url=env.get("SUPABASE_URL", "").strip().rstrip("/"),
            supabase_key=env.get("SUPABASE_SECRET_KEY", "").strip(),
            groq_keys=parse_keys(env.get("GROQ_API_KEYS"), env.get("GROQ_API_KEY")),
            groq_models=parse_keys(env.get("GROQ_MODEL")) or DEFAULT_MODELS,
            max_output_tokens=_env_int(env, "MAX_OUTPUT_TOKENS", 1000, 50, 4000),
            history_messages=_env_int(env, "HISTORY_MESSAGES", 10, 0, 40),
            daily_limit=_env_int(env, "DAILY_LIMIT", 2000, 1, 100000),
            daily_warn=_env_int(env, "DAILY_WARN", 400, 0, 100000),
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
        if not self.groq_keys:
            found.append("GROQ_API_KEYS (or GROQ_API_KEY) is not set.")
        return found
