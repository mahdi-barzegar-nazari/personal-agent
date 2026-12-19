"""Plain command handling, kept free of any I/O so it is easy to test."""
import platform

HELP = (
    "فعلاً این دستورها کار می‌کنن:\n"
    "/ping - تست زنده بودن\n"
    "/status - وضعیت\n"
    "/help - همین پیام"
)
NO_MODEL = "هنوز هیچ مدلی وصل نیست؛ این فقط اسکلت رباته. /help رو بزن."


def _command_name(text: str) -> str:
    stripped = text.strip()
    first = stripped.split(maxsplit=1)[0] if stripped else ""
    return first.split("@")[0].lower()


def reply_for(text: str) -> str:
    cmd = _command_name(text)
    if cmd == "/ping":
        return "pong"
    if cmd == "/status":
        return (
            f"روشنه. حالت: webhook روی ورسل. پایتون {platform.python_version()}. "
            "جلوگیری از پیام تکراری: فعال. مدل: وصل نیست."
        )
    if cmd in ("/start", "/help"):
        return HELP
    return NO_MODEL
