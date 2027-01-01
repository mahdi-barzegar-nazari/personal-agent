"""Plain commands that need no I/O, kept free of any dependency so they are easy to test."""
from typing import Optional

# (button label, the text it copies)
EXAMPLES = (
    ("یادآور", "فردا ساعت 9 یادم بنداز زنگ بزنم"),
    ("تکرار", "هر 2 ساعت آب یادم بنداز"),
    ("تغییر", "کوییز افتاد شنبه"),
    ("برنامه‌ی درس", "برای امتحان ریاضی برنامه بچین"),
    ("خبر", "از هوش مصنوعی چه خبر؟"),
    ("دنبال کردن", "هوش مصنوعی رو دنبال کن"),
    ("مرور صبح", "مرور صبح رو ساعت 8 بفرست"),
)
HELP = (
    "**دستیار شخصی تو**\n"
    "عادی بنویس، 🎙 ویس یا 🖼 عکس بفرست؛ قبل از هر ثبت ازت تأیید می‌گیرم.\n"
    "\n**📝 کار و یادآور**\n"
    f"- `{EXAMPLES[0][1]}`\n- `{EXAMPLES[1][1]}`\n- `{EXAMPLES[2][1]}`\n"
    "\n**📚 درس**\n"
    f"- `{EXAMPLES[3][1]}`\n"
    "\n**📰 خبر و مرور**\n"
    f"- `{EXAMPLES[4][1]}`\n- `{EXAMPLES[5][1]}`\n- `{EXAMPLES[6][1]}`\n"
    "- `خبر فوتبال رو هر جمعه ساعت 10 بفرست`\n"
    "\n**🔗 لینک**\n"
    "- لینک بفرست تا متنش رو بیارم؛ «دانلود + لینک» برای فایل\n"
    "- `آخرین ویدیوهای کانال ... تو یوتیوب` یا /yt اسم ویدیو\n"
    "\n**⚙️ دستورها**\n"
    "- /tasks لیست کارها\n"
    "- /delivery تلگرام یا بله؟\n"
    "- /status وضعیت و مصرف امروز\n"
    "- /selftest چک اتصال‌ها\n"
    "- /reset پاک کردن حافظه‌ی گفتگو\n"
    "- /agent و /duo بررسی کد"
)
UNKNOWN = "این دستور رو نمی‌شناسم. /help رو بزن."


def command_name(text: str) -> str:
    """'/Ping@my_bot arg' -> '/ping'; plain text -> ''."""
    stripped = text.strip()
    first = stripped.split(maxsplit=1)[0] if stripped else ""
    if not first.startswith("/"):
        return ""
    return first.split("@")[0].lower()


def reply_for(text: str) -> Optional[str]:
    """Answer for the simple commands, or None when the message needs something else."""
    cmd = command_name(text)
    if cmd == "/ping":
        return "pong"
    if cmd in ("/start", "/help"):
        return HELP
    return None
