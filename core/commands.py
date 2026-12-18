"""Plain command handling, kept free of Telegram imports so it is easy to test."""
import platform
import time

HELP = (
    "فعلاً این دستورها کار می‌کنن:\n"
    "/ping - تست زنده بودن\n"
    "/status - وضعیت و مدت روشن بودن\n"
    "/help - همین پیام"
)
NO_MODEL = "هنوز هیچ مدلی وصل نیست؛ این فقط اسکلت رباته. /help رو بزن."


def _command_name(text: str) -> str:
    first = text.strip().split(maxsplit=1)[0] if text.strip() else ""
    return first.split("@")[0].lower()


def reply_for(text: str, started_at: float, now: float = None) -> str:
    now = time.time() if now is None else now
    cmd = _command_name(text)
    if cmd == "/ping":
        return "pong"
    if cmd == "/status":
        minutes = int((now - started_at) // 60)
        return f"روشنه. مدت اجرا از آخرین استارت: {minutes} دقیقه. پایتون {platform.python_version()}. مدل: وصل نیست."
    if cmd in ("/start", "/help"):
        return HELP
    return NO_MODEL
