"""Opening times and shifts use the campaign calendar and local clock."""

import re
from datetime import date


def parse(label):
    value = label.strip().lower()
    if value in {"", "24/7", "круглосуточно", "24h"}:
        return 0, 1440, False
    match = re.fullmatch(
        r"(?:(будни|по будням|пн-пт|weekdays|ежедневно|daily)\s+)?"
        r"(\d{1,2})(?::(\d{2}))?\s*[-–—]\s*(\d{1,2})(?::(\d{2}))?",
        value,
    )
    if not match:
        return None
    a, b, c, d = [int(v or 0) for v in match.groups()[1:]]
    if a >= 24 or b >= 60 or c > 24 or d >= 60 or (c == 24 and d):
        return None
    start, finish = a * 60 + b, c * 60 + d
    if start == finish:
        return None
    return start, finish, match[1] not in (None, "ежедневно", "daily")


def remaining(party, start, end, weekdays):
    now = party.total() % 1440
    if end < start:
        end += 1440
        if now < start:
            now += 1440
    if not start <= now < end:
        return 0
    if weekdays:
        day, month, year = party.calendar().date(party.day)
        weekday = date(year, month, day).weekday()
        if (weekday - now // 1440) % 7 >= 5:
            return 0
    return end - now
