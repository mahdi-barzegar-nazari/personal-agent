"""Repeating reminders: when is the next one, and how to say it."""
from datetime import datetime, timedelta, timezone

TEHRAN = timezone(timedelta(hours=3, minutes=30))  # Iran has had no daylight saving since 2022
DAY = 24 * 60
QUIET_FROM, QUIET_UNTIL = 23, 8  # repeats shorter than a day pause at night unless the owner asked otherwise
MIN_MINUTES, MAX_MINUTES = 15, 60 * DAY


def out_of_quiet_hours(moment: datetime, minutes: int, night: bool) -> datetime:
    local = moment.astimezone(TEHRAN)
    if minutes >= DAY or night or QUIET_UNTIL <= local.hour < QUIET_FROM:
        return local
    morning = local.replace(hour=QUIET_UNTIL, minute=0, second=0, microsecond=0)
    return morning + timedelta(days=1) if local.hour >= QUIET_FROM else morning


def next_time(last: datetime, minutes: int, night: bool, now: datetime) -> datetime:
    """The first time after `now`. Missed ones are skipped, not sent in a burst."""
    step = timedelta(minutes=minutes)
    missed = max(0, int((now - last) / step))
    return out_of_quiet_hours(last + step * (missed + 1), minutes, night)


def describe(minutes: int, night: bool) -> str:
    for size, name in ((7 * DAY, "هفته"), (DAY, "روز"), (60, "ساعت"), (1, "دقیقه")):
        if minutes % size == 0:
            count = minutes // size
            break
    text = f"هر {name}" if count == 1 else f"هر {count} {name}"
    if minutes < DAY:
        text += "، شب‌ها هم" if night else f"، از {QUIET_FROM} تا {QUIET_UNTIL} نه"
    return text
