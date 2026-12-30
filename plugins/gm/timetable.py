"""Calendar windows in character records, including overnight shifts."""

import re
from dataclasses import dataclass
from functools import lru_cache

DAY = 1440
WEEK = {
    word: i
    for i, group in enumerate(
        (
            "пн понедельник mon monday 月曜 月曜日 星期一 周一",
            "вт вторник tue tuesday 火曜 火曜日 星期二 周二",
            "ср среда среду среды wed wednesday 水曜 水曜日 星期三 周三",
            "чт четверг thu thursday 木曜 木曜日 星期四 周四",
            "пт пятница пятницу пятницы fri friday 金曜 金曜日 星期五 周五",
            "сб суббота субботу субботы sat saturday 土曜 土曜日 星期六 周六",
            "вс воскресенье воскресенья sun sunday 日曜 日曜日 星期日 星期天 周日",
        )
    )
    for word in group.split()
}
GROUPS = {
    word: key
    for key, group in (
        ("weekday", "будни будням будних weekday weekdays 平日 工作日"),
        ("weekend", "выходные выходным выходных weekend weekends 週末 休日 周末"),
    )
    for word in group.split()
}
PARTS = {
    word: (start * 60, end * 60)
    for start, end, group in (
        (5, 12, "утро утром morning 朝 早晨 上午"),
        (12, 18, "день днем afternoon 昼 午後 下午"),
        (18, 23, "вечер вечером evening 夕方 晚上 傍晚"),
        (23, 5, "ночь ночью night 夜 深夜 夜间"),
        (0, 0, "всегда ежедневно always daily 終日 毎日 全天 每天"),
    )
    for word in group.split()
}
SPAN = re.compile(
    r"(?:с\s*)?(\d{1,2})(?:[:.](\d\d))?\s*(?:[-–—〜~到]|до|to)\s*(\d{1,2})(?:[:.](\d\d))?$"
)
DAILY = re.compile(r"^(?:(?:каждый день|ежедневно|every day|daily)(?:\s+|$)|(?:毎日|每天)\s*)")
SPECIFIC = re.compile(r"^(?:(?:день|day)\s*(\d{1,6})|第(\d{1,6})天|(\d{1,6})日目)\s*")
SPLIT = re.compile(r"\s+[—–-]\s+|[:：]\s+|\s*=\s*")
UNTIMED = re.compile(r"(.*?\d\s*[-–]\s*\d{1,2}(?:[:.]\d\d)?)\s+(.+)")


@dataclass(frozen=True)
class Window:
    group: str
    number: int
    start: int
    length: int

    def priority(self):
        return (
            ("date", "day", "weekday", "weekend", "all").index(self.group),
            self.length,
        )

    def applies(self, day, first):
        weekday = (first + day - 1) % 7
        if self.group == "date":
            return day == self.number
        if self.group == "day":
            return weekday == self.number
        if self.group == "all":
            return True
        return (weekday >= 5) == (self.group == "weekend")


def minute(hour, minutes, *, end=False):
    h, m = int(hour), int(minutes or 0)
    if (h >= 24 and not (end and h == 24 and m == 0)) or m >= 60:
        raise ValueError("invalid time")
    return (h * 60 + m) % DAY


@lru_cache(maxsize=1024)
def window(key):
    key = " ".join(key.casefold().replace("ё", "е").split())
    kind, number = "all", 0
    if match := DAILY.match(key):
        key = key[match.end() :] or "daily"
    elif match := SPECIFIC.match(key):
        kind, number = "date", int(next(x for x in match.groups() if x))
        if not number:
            raise ValueError("invalid day")
        key = key[match.end() :]
    else:
        key = re.sub(r"^(?:по|в|on)\s+", "", key)
        first, _, rest = key.partition(" ")
        if first in WEEK:
            kind, number, key = "day", WEEK[first], rest
        elif first in GROUPS:
            kind, key = GROUPS[first], rest
    if match := SPAN.fullmatch(key):
        start = minute(match[1], match[2])
        end = minute(match[3], match[4], end=True)
    elif key in PARTS:
        start, end = PARTS[key]
    elif key in {
        "весь день",
        "каждый день",
        "круглые сутки",
        "целый день",
        "all day",
    } or (not key and kind != "all"):
        start = end = 0
    else:
        raise ValueError("invalid window")
    return Window(kind, number, start, (end - start) % DAY or DAY)


def record(piece):
    fields = SPLIT.split(piece.strip(), maxsplit=1)
    if len(fields) != 2:
        if not (match := UNTIMED.fullmatch(piece.strip())):
            raise ValueError("missing activity")
        fields = match.groups()
    key, task = fields
    key = " ".join(key.lower().split())
    if not task.strip() or len(task) > 240:
        raise ValueError("invalid activity")
    return key, task.strip(), window(key)


def parse(raw):
    result = {}
    for part in re.split("[;；]", raw):
        pieces = []
        for value in re.split(r"[,，]\s*", part):
            try:
                record(value)
            except ValueError:
                if not pieces:
                    raise
                pieces[-1] += ", " + value
            else:
                pieces.append(value)
        group = ""
        for piece in pieces:
            key, task, span = record(piece)
            if span.group in {"weekday", "weekend"}:
                group = span.group
            elif span.group != "all" or DAILY.match(key):
                group = ""
            elif group:
                key = group + " " + key
            result[key] = task
    if not result or len(result) > 32:
        raise ValueError("invalid timetable")
    return result
