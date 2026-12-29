"""Timed guests share the campaign clock and stay at the place of their visit."""

import re

from . import knowledge, presence

DEFAULT = 90
MAXIMUM = 480
KEEP = 12
_ROLES = frozenset({
    "стилист", "парикмахер", "визажист", "врач", "доктор", "хирург", "медсестра", "курьер",
    "официант", "официантка", "таксист", "водитель", "продавец", "продавщица", "консультант",
    "stylist", "hairdresser", "barber", "doctor", "surgeon", "nurse", "courier", "waiter",
    "waitress", "driver", "salesperson", "consultant", "美容師", "理容師", "医師", "医者", "外科医", "看護師",
    "配達員", "宅配員", "店員", "運転手", "販売員", "スタイリスト", "コンサルタント", "造型师", "理发师", "化妆师", "医生", "外科医生",
    "护士", "快递员", "送货员", "服务员", "司机", "店员", "销售员", "顾问",
    "makeup artist", "taxi driver", "delivery driver", "メイク担当", "ウェイター", "ウェイトレス",
})
_INVERTED = re.compile(
    r"^(?:приехал[аи]?|пришел|пришл[аи]|вошел|вошл[аи]|явил(?:ся|ась|ись)|прибыл[аи]?) "
    r"([а-я]+)(?![\w-])")
_COMMAND = re.compile(r"(?:visit|визит|訪問|来访)(?:\s+([^|:：]+))?\s*[:：]\s*(.+)", re.I)
_PURPOSES = {
    "hair": re.compile(r"стриж|волос|парикмахер|haircut|hairdresser|barber|理发|カット|美容師|理容師"),
    "exam": re.compile(r"осмотр|врач|доктор|госпитал|doctor|checkup|examination|医生|检查|医師|医者|診察"),
    "parcel": re.compile(r"достав|посылк|курьер|delivery|parcel|courier|快递|送货|配達|宅配"),
}


def active(state, who):
    return next((row for row in state.get("visits", ()) if row["name"] == who and "closed" not in row), None)


def at(state, who, minute):
    for row in reversed(state.get("visits", ())):
        if row["name"] == who and "place" in row and row["start"] <= minute < row.get("closed", row["end"]):
            return row
    return None


def snapshot(party):
    now = party.total()
    return [row | {"remaining": row["end"] - now} for row in party.state.get("visits", ())
            if "closed" not in row and row["end"] > now]


def spoken(message):
    match = _COMMAND.fullmatch(message.strip())
    if not match:
        return ""
    who, details = match.groups()
    if details.casefold() in {"-", "—", "сброс", "конец", "нет", "ушёл", "ушла", "end", "終了", "结束"}:
        return "visit end|" + who.strip() if who else "visit clear"
    return "visit open|" + (who.strip() + "|" if who else "") + details


def _guest(state, raw):
    key = knowledge.roster_key(raw)
    if not key or "|" in raw or len(raw) > 80:
        raise ValueError("invalid guest")
    if any(knowledge.roster_key(n) == key for n in (state["name"], *state.get("heroes", {}))):
        raise ValueError("guest cannot be a hero")
    names = [n for n in state["npcs"] if knowledge.roster_key(n) == key]
    if len(names) > 1:
        raise ValueError("ambiguous guest")
    return names[0] if names else raw


def _remember(s, row):
    rows = s.setdefault("visits", [])
    if len(rows) >= KEEP:
        oldest = next((r for r in rows if "closed" in r), None)
        if not oldest:
            raise ValueError("too many active visits")
        rows.remove(oldest)
    rows.append(row)


def _start(s, who, reason, start, end, *, place=None, join=True):
    if active(s, who) or len(reason) > 80:
        raise ValueError("invalid or duplicate visit")
    location = place or s["location"]
    npc = s["npcs"].get(who, {})
    if npc.get("dead") or npc.get("location", location) != location:
        raise ValueError("guest unavailable")
    cast = s.get("company", {})
    if join and cast.get("place") == location and who not in cast["names"] and len(cast["names"]) >= 6:
        raise ValueError("scene full")
    _remember(s, {"name": who, "reason": reason, "start": start, "end": end, "place": location})
    if not npc:
        s["npcs"][who] = {"location": location, "trust": 0, "motive": ""}
    if join:
        presence.change(s, who, "back")


def finish(s, row, at, status="gone"):
    row["closed"] = at
    who = row["name"]
    presence.change(s, who, status)
    s["absent"][who]["since"] = at


def expire(party, labels):
    s = party.state
    notes = []
    for row in sorted(s.get("visits", ()), key=lambda r: r["end"]):
        if "closed" not in row and row["end"] <= party.total():
            finish(s, row, row["end"])
            notes.append(labels["expired"].format(name=row["name"]))
    return notes


def perform(party, arg, labels):
    s = party.state
    op, *args = (part.strip() for part in arg.split("|"))
    if op == "open" and 1 <= len(args) <= 3:
        who = _guest(s, args[0])
        reason = (args[1] if len(args) > 1 else "") or labels["general"]
        digits = args[2] if len(args) == 3 else ""
        if digits and not re.fullmatch("[0-9]{1,6}", digits):
            raise ValueError("invalid visit duration")
        minutes = min(MAXIMUM, max(15, int(digits or 0) or DEFAULT))
        _start(s, who, reason, party.total(), party.total() + minutes)
        return labels["open"].format(name=who, reason=reason, minutes=minutes)
    if op == "end" and len(args) == 1:
        target = _guest(s, args[0])
    elif op == "clear" and not args:
        target = ""
    else:
        raise ValueError("invalid visit action")
    names = []
    for row in s.get("visits", ()):
        if "closed" not in row and (not target or row["name"] == target):
            finish(s, row, party.total())
            names.append(row["name"])
    if not names:
        raise ValueError("no matching visit")
    return labels["closed"].format(name=", ".join(names))


def observe(party, line, roster, labels):
    s = party.state
    if match := _INVERTED.match(line):
        if match[1] in _ROLES:
            line = match[1] + " пришел" + line[match.end():]
    if line.startswith("the ") and line[4:].partition(" ")[0] in _ROLES:
        line = line[4:]
    for who, status in presence.movements(s, line, roster):
        current = active(s, who)
        if current and status != "back":
            finish(s, current, party.total(), status)
        elif status == "back" and not current and knowledge.roster_key(who) in _ROLES:
            purpose = next((key for key, regex in _PURPOSES.items() if regex.search(line)), "general")
            try:
                _start(s, who, labels[purpose], party.total(), party.total() + DEFAULT)
            except ValueError:
                # A remote guest or a full cast cannot invalidate a saved narrative.
                continue
        else:
            presence.change(s, who, status)


def restore(party, who, reason, start, end, closed):
    s = party.state
    who = _guest(s, who)
    now = party.total()
    npc = s["npcs"].get(who, {})
    place = npc.get("location", s["location"])
    if closed:
        # The original journal has no actual departure time or historical location.
        _remember(s, {"name": who, "reason": reason, "start": start, "end": end, "closed": None})
        return False
    if end <= now or who in s.get("absent", {}) or npc.get("dead"):
        _remember(s, {"name": who, "reason": reason, "start": start, "end": end,
                      "closed": end if end <= now else None})
        if end <= now and npc and not npc.get("dead") and who not in s.get("absent", {}):
            presence.change(s, who, "gone")
            s["absent"][who]["since"] = end
        return end <= now
    _start(s, who, reason, start, end, place=place, join=place == s["location"])
    return False
