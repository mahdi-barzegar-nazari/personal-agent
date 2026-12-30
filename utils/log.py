"""Logging with secret redaction applied to the final text, including tracebacks."""
import logging
import re

# No \b on the Telegram pattern: in API URLs the token directly follows "bot" (/bot123456:AAA.../getMe).
_PATTERNS = (
    re.compile(r"\d{6,12}:[A-Za-z0-9_-]{30,}"),                              # Telegram bot token
    re.compile(r"sb_secret_[A-Za-z0-9_-]{10,}"),                              # Supabase secret key
    re.compile(r"gsk_[A-Za-z0-9]{16,}"),                                      # Groq API key
    re.compile(r"AIza[A-Za-z0-9_-]{30,}"),                                    # Google API key
    re.compile(r"tvly-[A-Za-z0-9_-]{16,}"),                                   # Tavily API key
    re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),  # JWT (legacy Supabase keys)
)


def redact(text: str) -> str:
    for pattern in _PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    return text


class RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


def setup_logging(level: int = logging.INFO) -> None:
    root = logging.getLogger()
    if any(isinstance(h.formatter, RedactingFormatter) for h in root.handlers):
        return  # already configured (serverless modules can be imported more than once)
    handler = logging.StreamHandler()
    handler.setFormatter(RedactingFormatter("%(levelname)s %(name)s: %(message)s"))
    root.handlers[:] = [handler]
    root.setLevel(level)
    for noisy in ("urllib3", "requests"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
