"""Gregorian <-> Jalali (Persian calendar) conversion, stdlib only, so dates are computed by code, not by the model."""
from datetime import date, timedelta

MONTHS = ("فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور", "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند")
WEEKDAYS = ("دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه", "شنبه", "یکشنبه")  # date.weekday(): Monday = 0
_BEFORE_MONTH = (0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334)


def to_jalali(day: date):
    """(year, month, day)."""
    gy, gm, gd = day.year, day.month, day.day
    jy = -1595
    leap_year = gy + 1 if gm > 2 else gy
    days = 355666 + 365 * gy + (leap_year + 3) // 4 - (leap_year + 99) // 100 + (leap_year + 399) // 400 + gd
    days += _BEFORE_MONTH[gm - 1]
    jy += 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        return jy, 1 + days // 31, 1 + days % 31
    return jy, 7 + (days - 186) // 30, 1 + (days - 186) % 30


def from_jalali(year: int, month: int, day: int) -> date:
    """Raises ValueError for a date that does not exist."""
    if not (1300 <= year <= 1600 and 1 <= month <= 12 and 1 <= day <= 31):
        raise ValueError("not a Jalali date")
    guess = date(year + 621, 3, 21) + timedelta(days=(month - 1) * 31 - max(0, month - 7) + day - 1)
    for shift in (0, -1, 1, -2, 2):
        candidate = guess + timedelta(days=shift)
        if to_jalali(candidate) == (year, month, day):
            return candidate
    raise ValueError("not a Jalali date")


def describe(day: date) -> str:
    """'پنجشنبه 10 دی (2026-12-31)'."""
    _, month, number = to_jalali(day)
    return f"{WEEKDAYS[day.weekday()]} {number} {MONTHS[month - 1]} ({day.isoformat()})"
