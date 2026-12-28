"""Plain commands that need no I/O, kept free of any dependency so they are easy to test."""
from typing import Optional

HELP = (
    "فعلاً این دستورها کار می‌کنن:\n"
    "/ping - تست زنده بودن\n"
    "/status - وضعیت و مصرف امروز\n"
    "/agent <هدف> - ایجنت فقط‌خواندنی روی ریپوهای گیت‌هاب\n"
    "/duo <هدف> - کدنویس و منتقد (دو مدل) با سقف دور\n"
    "/web <سؤال> - جستجوی وب و جواب با منبع\n"
    "/tasks - لیست کارهای باز\n"
    "/bale_setup - وصل کردن ربات بله (یک بار)\n"
    "عادی بگو: «هر 2 ساعت آب یادم بنداز»، «کوییز افتاد شنبه»، «مرور صبح ساعت 8»، «دلار چنده؟»، «هوش مصنوعی رو دنبال کن»، «برای امتحان ریاضی برنامه بچین»\n"
    "/rtl <متن> - متن رو با علامت راست‌به‌چین برمی‌گردونه تا هر جا کپی کنی راست‌چین بمونه\n"
    "/models - مدل‌هایی که الان Groq بهت می‌ده\n"
    "/selftest - چک همه‌ی اتصال‌ها\n"
    "/reset - پاک کردن حافظه‌ی گفتگو\n"
    "/help - همین پیام\n"
    "عادی هم بنویس (مثلاً «پنجشنبه امتحان شبکه دارم»)؛ قبل از ثبت، ازت تأیید می‌گیرم."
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
