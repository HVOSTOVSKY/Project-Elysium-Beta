"""Time a contact's current task separately from travel and the daily schedule."""

import re

from . import presence

DAY = 1440
BUSY = 180
FIELDS = {"занятие", "делает", "activity", "行動", "活动"}
_TRIP = re.compile(
    r"\b(?:командиров\w*|в отъезде|уехал\w*|улетел\w*|в отпуск\w*|в рейс\w*|"
    r"на вахт\w*|в экспедици\w*|в поездк\w*|away|abroad|out of town|"
    r"on (?:an? )?(?:business trip|expedition|trip|vacation|leave|holiday))\b|"
    r"出張|旅行中|遠征|外出中|出差|在外地|去旅行|远征|休假"
)
_DURATION = re.compile(
    r"(?:\bна\s+|\bfor\s+)(?:(\d{1,3}|a couple of|one|two|a|пару)\s*)?"
    r"(дн\w*|день|сут\w*|нед\w*|месяц\w*|выходные|days?|weeks?|months?|(?:the )?weekend)\b"
    r"|(?<!\d)(\d{1,3}|一|二|两|三|四|五|六|七|八|九|十)\s*(日間?|天|週間?|周|か月|ヶ月|个月)"
)
_BACK = re.compile(
    r"\b(?:вернул(?:ся|ась|ись)|приехал[аи]? домой|прилетел[аи]?|дома|"
    r"(?:came|is) back|back home|returned(?: home)?|at home)\b|帰宅した|戻ってきた|回家了|回来了"
)
_UNCERTAIN = re.compile(
    r"[?？]|\b(?:не|если|завтра|собирается|планирует|бы|not|never|if|might|will|tomorrow|no longer)\b"
    r"|予定|ない|なかった|もし|明日|没有|没去|明天|如果|打算|计划"
)
_NUMBERS = dict(zip("一二三四五六七八九十", range(1, 11), strict=True))
_NUMBERS.update({"两": 2, "a couple of": 2, "two": 2, "пару": 2})


def duration(text):
    text = text.casefold()
    if _UNCERTAIN.search(text) or not _TRIP.search(text):
        return 0
    span = _DURATION.search(text)
    if not span:
        return 3 * DAY
    count = span[1] or span[3] or "1"
    unit = span[2] or span[4]
    if unit.endswith(("выходные", "weekend")):
        return 2 * DAY
    days = int(count) if count.isdecimal() else _NUMBERS.get(count, 1)
    if unit.startswith(("месяц", "month")) or unit.endswith("月"):
        days *= 30
    elif unit.startswith(("нед", "week", "週", "周")):
        days *= 7
    return days * DAY


def clear(npc):
    npc.pop("activity_at", None)
    npc.get("details", {}).pop("занятие", None)


def depart(s, who, reason, until):
    from . import visits

    now = s["hour"] * 60 + s.get("minute", 0)
    if row := visits.active(s, who):
        visits.finish(s, row, now, "far")
    else:
        presence.change(s, who, "far")
    s["absent"][who].update(reason=reason, until=until, since=now)


def set_task(s, who, text):
    from .campaigns import checked, public

    npc = s["npcs"][who]
    value = public(checked(text, 300))
    if value in {"", "-", "–", "—"}:
        clear(npc)
        return
    now = s["hour"] * 60 + s.get("minute", 0)
    folded = value.casefold()
    if npc.get("dead"):
        clear(npc)
        return
    if not _UNCERTAIN.search(folded) and _BACK.search(folded):
        if "until" in s.get("absent", {}).get(who, {}):
            presence.change(s, who, "back")
    elif minutes := duration(value):
        depart(s, who, value, now + minutes)
    npc.setdefault("details", {})["занятие"] = value
    npc["activity_at"] = now


def tick(party):
    now = party.total()
    absent = party.state.get("absent", {})
    for who, npc in party.state["npcs"].items():
        if now - npc.get("activity_at", now) > BUSY:
            clear(npc)
        if absent.get(who, {}).get("until", now + 1) <= now:
            del absent[who]
