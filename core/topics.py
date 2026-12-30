"""When a followed topic is due. Without its own time it comes with the morning brief, every day."""
import re
from datetime import date, datetime, timedelta

from utils import jalali

MAX_EVERY_DAYS = 30
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")  # date.weekday() order


def first_day(now: datetime, clock: tuple, weekday=None) -> date:
    """Today when the time is still ahead (and the weekday fits), otherwise the next fitting day."""
    day = now.date() if clock > (now.hour, now.minute) else now.date() + timedelta(days=1)
    while weekday is not None and day.weekday() != weekday:
        day += timedelta(days=1)
    return day


def following_day(due, today: date, every: int) -> date:
    """Keeps the rhythm: a weekly topic sent late on Saturday is still due next Friday."""
    day = due or today
    while day <= today:
        day += timedelta(days=every)
    return day


def read_schedule(arguments: dict, now: datetime, parse_time):
    """{'at_time', 'every_days', 'next_due'} from the model's arguments; all None/1 = with the brief."""
    weekday = str(arguments.get("weekday") or "").strip().lower() or None
    if weekday and weekday not in WEEKDAYS:
        raise ValueError("روز هفته نامعتبر بود")
    every = 7 if weekday else int(arguments.get("every_days") or 1)
    if not 1 <= every <= MAX_EVERY_DAYS:
        raise ValueError(f"فاصله باید بین 1 تا {MAX_EVERY_DAYS} روز باشه")
    value = str(arguments.get("time") or "").strip().lower()
    if not value or value == "brief":
        if every != 1:
            raise ValueError("ساعتش رو هم بگو")
        return {"at_time": None, "every_days": 1, "next_due": None}
    clock = parse_time(value)
    day = first_day(now, clock, WEEKDAYS.index(weekday) if weekday else None)
    return {"at_time": f"{clock[0]:02d}:{clock[1]:02d}", "every_days": every, "next_due": day}


def describe(topic: dict) -> str:
    at, every = topic.get("at_time"), topic.get("every_days") or 1
    if not at:
        return "همراه مرور صبح"
    day = topic.get("next_due")
    if every == 1:
        text = "هر روز"
    elif every == 2:
        text = "یه روز در میون"
    elif every == 7:
        text = f"هر {jalali.WEEKDAYS[day.weekday()]}" if day else "هفته‌ای یه بار"
    else:
        text = f"هر {every} روز"
    text += f" ساعت {at}"
    if day and every > 1:
        number = jalali.to_jalali(day)
        text += f" (بعدی: {number[2]} {jalali.MONTHS[number[1] - 1]})"
    return text


def button_data(topic_id: int, schedule: dict) -> str:
    """The whole change fits in the button (64 bytes), so nothing has to be stored before it is pressed."""
    at = (schedule["at_time"] or "brief").replace(":", "")
    day = schedule["next_due"].strftime("%Y%m%d") if schedule["next_due"] else "0"
    return f"t:sched:{topic_id}:{schedule['every_days']}:{at}:{day}"


def from_button(data: str):
    """(topic_id, schedule) or None."""
    match = re.fullmatch(r"t:sched:(\d{1,18}):(\d{1,2}):([0-2]\d[0-5]\d|brief):(\d{8}|0)", data or "")
    if not match:
        return None
    at = None if match[3] == "brief" else f"{match[3][:2]}:{match[3][2:]}"
    day = None if match[4] == "0" else datetime.strptime(match[4], "%Y%m%d").date()
    return int(match[1]), {"at_time": at, "every_days": int(match[2]), "next_due": day}
