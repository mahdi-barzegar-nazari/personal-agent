"""Logging with secret redaction applied to the final text, including tracebacks."""
import logging
import re

# Telegram bot tokens look like 123456789:AAxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
# No \b: in API URLs the token directly follows "bot" (/bot123456:AAA.../getMe).
_TOKEN = re.compile(r"\d{6,12}:[A-Za-z0-9_-]{30,}")


def redact(text: str) -> str:
    return _TOKEN.sub("[REDACTED]", text)


class RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


def setup_logging(level: int = logging.INFO) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(RedactingFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    # These libraries can log request URLs, and a Telegram URL contains the bot token.
    for noisy in ("urllib3", "requests", "TeleBot"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
