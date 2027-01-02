"""Settings read from environment variables (Vercel project env vars in production)."""
import re
from dataclasses import dataclass, field
from typing import Mapping, Optional

_SECRET_RE = re.compile(r"^[A-Za-z0-9_-]{16,256}$")  # Telegram's secret_token alphabet and length limits
_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
# llama-3.3-70b-versatile was retired by Groq on 2026-08-16. Models are tried in this order.
DEFAULT_MODELS = ("openai/gpt-oss-120b", "openai/gpt-oss-20b")
# The critic uses a different model family on purpose: independent mistakes, less rubber-stamping.
DEFAULT_CRITIC_MODELS = ("qwen/qwen3.8-27b", "openai/gpt-oss-20b")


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


def _effort(raw: str) -> str:
    value = raw.strip().lower()
    if value == "off":
        return ""
    return value if value in ("low", "medium", "high") else "low"


def parse_keys(*values) -> tuple:
    """Comma-separated key lists -> de-duplicated tuple; the order written is the rotation order."""
    keys = []
    for value in values:
        for item in (value or "").split(","):
            key = item.strip()
            if key and key not in keys:
                keys.append(key)
    return tuple(keys)


def parse_ids(text: str) -> tuple:
    """'1,2' -> (1, 2). One bad entry gives () so a typo never opens or half-opens the bot."""
    parts = [p for p in re.split(r"[,،\s]+", (text or "").strip()) if p]
    return tuple(dict.fromkeys(int(p) for p in parts)) if parts and all(p.isdigit() for p in parts) else ()


@dataclass(frozen=True)
class Settings:
    # repr=False: secrets must never show up if someone prints or logs this object.
    telegram_token: str = field(default="", repr=False)
    owner_id: Optional[int] = None  # the first id: data is stored under it and automatic messages go to it
    owner_ids: tuple = ()  # all of the owner's Telegram accounts
    webhook_secret: str = field(default="", repr=False)
    supabase_url: str = ""
    supabase_key: str = field(default="", repr=False)
    groq_keys: tuple = field(default=(), repr=False)
    groq_models: tuple = DEFAULT_MODELS
    max_output_tokens: int = 1000
    history_messages: int = 10
    daily_limit: int = 2000  # hard safety net, far above normal personal use
    daily_warn: int = 400    # soft threshold: only adds a warning line, never blocks
    github_token: str = field(default="", repr=False)  # fine-grained, read-only
    github_repos: tuple = ()  # allow-list, "owner/name"
    agent_max_steps: int = 6
    tavily_keys: tuple = field(default=(), repr=False)  # optional: enables /web
    gemini_keys: tuple = field(default=(), repr=False)  # optional: writes web and news answers
    gemini_models: tuple = ("gemini-3.5-flash-lite",)
    youtube_keys: tuple = field(default=(), repr=False)  # optional: YouTube Data API v3
    bale_token: str = field(default="", repr=False)  # optional: Bale as a second door
    bale_owner_id: str = ""
    tick_secret: str = field(default="", repr=False)  # optional: enables reminders and the brief
    critic_models: tuple = DEFAULT_CRITIC_MODELS
    duo_max_rounds: int = 2
    reasoning_effort: str = "low"   # sent to gpt-oss models only; "off" disables it
    request_token_budget: int = 7000  # Groq's free tier allows 8,000 tokens per minute per model

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "Settings":
        return cls(
            telegram_token=env.get("TELEGRAM_BOT_TOKEN", "").strip(),
            owner_id=next(iter(parse_ids(env.get("OWNER_TELEGRAM_ID", ""))), None),
            owner_ids=parse_ids(env.get("OWNER_TELEGRAM_ID", "")),
            webhook_secret=env.get("WEBHOOK_SECRET", "").strip(),
            supabase_url=env.get("SUPABASE_URL", "").strip().rstrip("/"),
            supabase_key=env.get("SUPABASE_SECRET_KEY", "").strip(),
            groq_keys=parse_keys(env.get("GROQ_API_KEYS"), env.get("GROQ_API_KEY")),
            groq_models=parse_keys(env.get("GROQ_MODEL")) or DEFAULT_MODELS,
            max_output_tokens=_env_int(env, "MAX_OUTPUT_TOKENS", 1000, 50, 4000),
            history_messages=_env_int(env, "HISTORY_MESSAGES", 10, 0, 40),
            daily_limit=_env_int(env, "DAILY_LIMIT", 2000, 1, 100000),
            daily_warn=_env_int(env, "DAILY_WARN", 400, 0, 100000),
            github_token=env.get("GITHUB_TOKEN", "").strip(),
            github_repos=parse_keys(env.get("GITHUB_REPOS")),
            agent_max_steps=_env_int(env, "AGENT_MAX_STEPS", 6, 1, 12),
            tavily_keys=parse_keys(env.get("TAVILY_API_KEYS"), env.get("TAVILY_API_KEY")),
            tick_secret=env.get("TICK_SECRET", "").strip(),
            bale_token=env.get("BALE_BOT_TOKEN", "").strip(),
            youtube_keys=parse_keys(env.get("YOUTUBE_API_KEYS"), env.get("YOUTUBE_API_KEY")),
            gemini_keys=parse_keys(env.get("GEMINI_API_KEYS"), env.get("GEMINI_API_KEY")),
            gemini_models=parse_keys(env.get("GEMINI_MODEL")) or ("gemini-3.5-flash-lite",),
            bale_owner_id=env.get("OWNER_BALE_ID", "").strip(),
            critic_models=parse_keys(env.get("CRITIC_MODEL")) or DEFAULT_CRITIC_MODELS,
            duo_max_rounds=_env_int(env, "DUO_MAX_ROUNDS", 2, 1, 5),
            reasoning_effort=_effort(env.get("REASONING_EFFORT", "")),
            request_token_budget=_env_int(env, "REQUEST_TOKEN_BUDGET", 7000, 1000, 200000),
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
        if bool(self.github_token) != bool(self.github_repos):
            found.append("GITHUB_TOKEN and GITHUB_REPOS must be set together (or both left out to disable the agent).")
        if any(not _REPO_RE.match(repo) for repo in self.github_repos):
            found.append("GITHUB_REPOS must look like owner/name,owner/name.")
        return found

    @property
    def bale_owners(self) -> tuple:
        """The owner's Bale accounts. A wrong value only closes Bale; it must not stop the whole bot."""
        return parse_ids(self.bale_owner_id)

    @property
    def bale_owner(self):
        return next(iter(self.bale_owners), None)

    @property
    def reminders_enabled(self) -> bool:
        """A missing or malformed TICK_SECRET only turns reminders off; it must not stop the whole bot."""
        return bool(_SECRET_RE.match(self.tick_secret))

    @property
    def agent_enabled(self) -> bool:
        return bool(self.github_token and self.github_repos)
