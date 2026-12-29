"""One-shot appointments on the campaign clock, shared by records and player actions."""

import re
from datetime import date

from . import dates, employment, timetable
from .timetable import DAY

NOTICE = 90
RELATIVE = {
    name: offset
    for offset, names in enumerate(
        (
            ("сегодня", "today", "今天", "今日"),
            ("завтра", "tomorrow", "明天", "明日"),
            ("послезавтра", "day after tomorrow", "后天", "明後日"),
        )
    )
    for name in names
}
PERIODS = {
    word: at
    for at, names in (
        (0, "полночь midnight 午夜 深夜"),
        (360, "рассвет рассвете dawn 黎明 夜明け"),
        (480, "утро утром morning 早上 朝"),
        (510, "завтрак завтраку breakfast 早餐 朝食"),
        (720, "полдень noon 中午 正午"),
        (810, "обед обеду lunch 午餐 昼食"),
        (780, "днем afternoon 下午 昼"),
        (1140, "вечер вечером evening 晚上 夕方"),
        (1170, "ужин ужину dinner 晚餐 夕食"),
        (1200, "закат закате sunset 日落 日没"),
        (1380, "ночь ночью night 夜间 夜"),
    )
    for word in names.split()
}
PERIOD = re.compile(r"(?<![а-яa-z])(?:к |в |на |at |の)?(" + "|".join(PERIODS) + r")$")
CLOCK = re.compile(r"(?<![0-9а-яa-z])(?:в |at )?([01]?\d|2[0-3]):([0-5]\d)$")
SPOKEN_HOUR = re.compile(
    r"(?:^| )(?:в |at )([01]?\d|2[0-3])(?: *(утра|дня|вечера|ночи|am|pm))?$"
)
LATER = re.compile(
    r"через (\d{1,2}) (?:день|дня|дней|сутки|суток)|in (\d{1,2}) days?|(\d{1,2})\s*(?:日後|天后)"
)


def split_time(stamp):
    if hit := CLOCK.search(stamp):
        minute = int(hit[1]) * 60 + int(hit[2])
    elif hit := SPOKEN_HOUR.search(stamp):
        hour, part = int(hit[1]), hit[2]
        if part and not 1 <= hour <= 12:
            raise ValueError("invalid hour")
        if part in ("дня", "вечера", "pm"):
            hour = hour % 12 + 12
        if part in ("ночи", "am"):
            hour %= 12
        minute = hour * 60
    elif hit := PERIOD.search(stamp):
        minute = PERIODS[hit[1]]
    else:
        return stamp, None
    return stamp[: hit.start()].rstrip(" ,，"), minute


def when(party, stamp):
    day, minute = split_time(" ".join(stamp.casefold().replace("ё", "е").split()))
    if not day and minute is None:
        raise ValueError("missing time")
    if minute is None:
        minute = 600
    offset = (party.day - 1) * DAY + minute
    weekday = day.removeprefix("on ").removeprefix("в ")
    if not day:
        return offset + (DAY if offset <= party.total() else 0)
    if day in RELATIVE:
        return offset + RELATIVE[day] * DAY
    if weekday in timetable.WEEK:
        today = (employment.first_day(party) + party.day - 1) % 7
        target = offset + (timetable.WEEK[weekday] - today) % 7 * DAY
        return target + 7 * DAY if target <= party.total() else target
    if hit := LATER.fullmatch(day):
        return offset + int(next(v for v in hit.groups() if v)) * DAY
    if hit := timetable.SPECIFIC.fullmatch(day):
        number = int(next(v for v in hit.groups() if v))
        if not 1 <= number <= 100000:
            raise ValueError("invalid campaign day")
        return (number - 1) * DAY + minute
    cal = party.calendar()
    if cal.kind == dates.GREG and re.fullmatch(r"\d{4}-?\d{2}-?\d{2}", day):
        target = date.fromisoformat(day)
        return offset + (target - date(*reversed(cal.date(party.day)))).days * DAY
    if " " in day:
        names = dates.MONTHS if cal.kind == dates.GREG else dates.OWN_MONTHS
        if day.split()[1] not in names:
            raise ValueError("invalid month")
    if re.fullmatch(r"\d{1,2}\.\d{1,2}\.\d{4}|\d{1,2} [а-я]+(?: \d{3,4})?", day):
        found = cal.find(day)
        if found and found[1:] == (0, len(day)):
            return (found[0] - 1) * DAY + minute
    raise ValueError("invalid date")


def add(s, at, what, place="", who=""):
    rows = s.setdefault("appointments", [])
    if (
        len(rows) >= 80
        or type(at) is not int
        or at <= s["hour"] * 60 + s.get("minute", 0)
    ):
        raise ValueError("invalid appointment")
    if not what or any(len(x) > 120 for x in (what, place, who)):
        raise ValueError("invalid appointment")
    item = {"at": at, "what": what, "place": place, "who": who}
    if any(all(existing[k] == v for k, v in item.items()) for existing in rows):
        raise ValueError("duplicate appointment")
    s["appointment_id"] = s.get("appointment_id", 0) + 1
    item["id"] = s["appointment_id"]
    rows.append(item)
    rows.sort(key=lambda row: row["at"])
    return item


def label(party, item):
    days, minute = divmod(item["at"], 1440)
    hm = f"{minute // 60:02}:{minute % 60:02}"
    return " · ".join(
        filter(
            None,
            (
                f"#{item['id']}",
                party.calendar().text(days + 1),
                hm,
                item["what"],
                item["place"],
                item["who"],
            ),
        )
    )


def change(party, verb, arg):
    if verb == "event":
        parts = [x.strip() for x in arg.split("|")]
        if not 2 <= len(parts) <= 4:
            raise ValueError("invalid appointment")
        return label(party, add(party.state, when(party, parts[0]), *parts[1:]))
    rows = party.state.get("appointments", [])
    for item in rows:
        if str(item["id"]) == arg:
            rows.remove(item)
            return label(party, item)
    raise ValueError("unknown appointment")


def upcoming(party):
    now = party.total()
    return next(
        (item for item in party.state.get("appointments", []) if now < item["at"] <= now + NOTICE),
        None,
    )


def here(party, item):
    return not item["place"] or employment.same_site(party.state["location"], item["place"])


def tick(party, old, new):
    rows = party.state.get("appointments", [])
    due = [item for item in rows if old < item["at"] <= new]
    if due:
        party.state["appointments"] = [item for item in rows if item not in due]
    return ["📅 " + label(party, item) for item in due]
