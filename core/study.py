"""Study plans: the model names the sessions, the code puts them on days."""
from datetime import date, timedelta

MAX_SESSIONS = 14
MAX_SESSION_CHARS = 100


def spread(count: int, today: date, exam: date, start_today: bool) -> list:
    """One date per session, in order, from tomorrow (or today) to the day before the exam. With more days than
    sessions they are spaced out and the last one is the day before the exam; with fewer, days take several."""
    if exam <= today:
        raise ValueError("تاریخ امتحان باید بعد از امروز باشه")
    first = today if start_today or exam == today + timedelta(days=1) else today + timedelta(days=1)
    days = [first + timedelta(days=n) for n in range((exam - first).days)]
    if count > len(days):
        return [days[i * len(days) // count] for i in range(count)]
    if count == 1:
        return [days[-1]]
    return [days[round(i * (len(days) - 1) / (count - 1))] for i in range(count)]


def session_titles(subject: str, sessions) -> list:
    if not isinstance(sessions, list):
        raise ValueError("سرفصل‌ها معلوم نبود")
    names = [" ".join(str(s).split()) for s in sessions]
    names = [n for n in names if n]
    if not names:
        raise ValueError("سرفصل‌ها معلوم نبود")
    if len(names) > MAX_SESSIONS:
        raise ValueError(f"حداکثر {MAX_SESSIONS} جلسه؛ سرفصل‌ها رو ادغام کن")
    if any(len(n) > MAX_SESSION_CHARS for n in names):
        raise ValueError("عنوان یکی از جلسه‌ها خیلی بلنده")
    return [f"📚 {subject}: {n}" for n in names]
