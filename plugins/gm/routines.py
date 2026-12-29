"""Resolve the same character plan for encounters, letters, scenes and the calendar."""

import datetime as dt
import re
import zlib

from . import dates, timetable, visits
from .timetable import DAY


def first_weekday(party):
    cal = party.calendar()
    if cal.kind == dates.GREG and 1 <= cal.year <= 9999:
        return (dt.date(cal.year, 1, 1).weekday() + cal.start - 1) % 7
    return party.state.get("week_start", 0) % 7


def locations(s, npc):
    return dict.fromkeys(
        [
            npc.get("base", npc["location"]),
            *npc.get("places", []),
            *s["places"],
            *s.get("map", {}),
        ]
    )


def automatic(s, name, npc):
    home = npc.get("base", npc["location"])
    choices = [p for p in (npc.get("places") or locations(s, npc)) if p != home]
    if not choices:
        raise ValueError("no second location")
    rank = zlib.crc32((s["world"] + "|" + name).encode())
    start = 7 + rank % 3
    end = start + 8
    workplace = choices[rank % len(choices)]
    after = choices[(rank + 1) % len(choices)]
    plan = {f"weekdays {start}-{end}": workplace, "weekends 10-14": after}
    if after != workplace:
        plan[f"{end}-19"] = after
    return plan


def assign(s, name, npc, raw, *, merge=False):
    raw = raw.strip()
    slots = {}
    plan = {}
    if raw == "auto":
        plan = automatic(s, name, npc)
    elif raw == "clear":
        pass
    elif re.match(r"^\d{1,2}:\d\d\s*=", raw):
        for pair in raw.split(";"):
            when, _, where = pair.strip().partition("=")
            where = where.strip()
            if not re.fullmatch(r"\d{1,2}:\d\d", when.strip()):
                raise ValueError("invalid routine")
            key = str(timetable.minute(*when.strip().split(":")))
            if key in slots or not where or where not in locations(s, npc):
                raise ValueError("invalid destination")
            slots[key] = where
    else:
        try:
            plan = timetable.parse(raw)
        except ValueError:
            if merge and raw and not re.search(r"\d\s*[-:–]|[—=]", raw):
                npc["routine"] = raw
                return
            raise
        if merge and npc.get("plan"):
            plan = {**npc["plan"], **plan}
            raw = "; ".join(f"{key} — {task}" for key, task in plan.items())
            if len(raw) > 500:
                raise ValueError("combined routine too long")
        if len(plan) > 32:
            raise ValueError("too many windows")
    npc.setdefault("base", npc["location"])
    for field in ("plan", "routine", "schedule"):
        npc.pop(field, None)
    if slots:
        npc["schedule"] = slots
    if plan:
        npc["plan"] = plan
    if raw == "clear":
        npc["location"] = npc.pop("base")
    else:
        npc["routine"] = raw


def planned(npc):
    return not npc.get("dead") and (npc.get("schedule") or npc.get("plan"))


class Route:
    def __init__(self, party, npc):
        self.base = npc.get("base", npc["location"])
        self.daily = {int(k): v for k, v in npc.get("schedule", {}).items()}
        self.first = first_weekday(party)
        self.entries = []
        known = {p.casefold(): p for p in locations(party.state, npc)}
        for key, task in npc.get("plan", {}).items():
            head, _, activity = re.sub(r"\s+[–-]\s+", " — ", task, count=1).partition(
                " — "
            )
            place = known.get(task.casefold()) or known.get(head.casefold())
            self.entries.append(
                (timetable.window(key), place or self.base, activity if place else task)
            )
        self.entries.sort(key=lambda entry: entry[0].priority())

    def at(self, total):
        for span, place, task in self.entries:
            day, elapsed = divmod(total - span.start, DAY)
            if elapsed < span.length and span.applies(day + 1, self.first):
                return place, task
        if self.daily:
            return self.daily[min(self.daily, key=lambda t: (total - t) % DAY)], ""
        return self.base, ""

    def changes(self, old, new):
        points = set()
        for day in range(old // DAY - 1, new // DAY + 1):
            points.update(day * DAY + minute for minute in self.daily)
            for span, _, _ in self.entries:
                if span.applies(day + 1, self.first):
                    start = day * DAY + span.start
                    points.update((start, start + span.length))
        prev = self.at(old)
        for at in sorted(t for t in points if old < t <= new):
            current = self.at(at)
            if current != prev:
                yield at, current
                prev = current


def current(party, npc, total):
    if planned(npc) and "routine" not in party.state.get("disabled", []):
        return Route(party, npc).at(total)[0]
    return npc["location"]


def info(party):
    if "routine" in party.state.get("disabled", []):
        return {}
    now = party.total()
    result = {}
    for name, npc in party.state["npcs"].items():
        if not planned(npc) or "until" in party.state.get("absent", {}).get(name, {}):
            continue
        route = Route(party, npc)
        place, activity = route.at(now)
        visit = visits.active(party.state, name)
        if visit:
            place, activity = visit["place"], visit["reason"]
        events = []
        after = visit["end"] if visit else now
        changes = list(route.changes(after, now + 3 * DAY))
        if visit:
            changes.insert(0, (after, route.at(after)))
        for at, (target, task) in changes:
            events.append(
                {
                    "at": at,
                    "place": target,
                    "activity": task,
                    "date": party.calendar().text(at // DAY + 1),
                    "time": clock(at),
                }
            )
            if len(events) == 12:
                break
        result[name] = {
            "place": place,
            "activity": npc.get("details", {}).get("занятие", activity),
            "next": events[0] if events else None,
            "ahead": events,
        }
    return result


def clock(at):
    return f"{at // 60 % 24:02}:{at % 60:02}"


def tick(party, old, new):
    if "routine" in party.state.get("disabled", []) or not 0 < new - old <= DAY:
        return []
    changes = []
    for name, npc in party.state["npcs"].items():
        if not planned(npc):
            continue
        for at, (where, task) in Route(party, npc).changes(old, new):
            if at < party.state.get("absent", {}).get(name, {}).get("until", 0):
                continue
            if visits.at(party.state, name, at):
                continue
            changes.append(
                (at, " · ".join(filter(None, (clock(at), name, where, task))))
            )
    return [line for _, line in sorted(changes)[:12]]


def restore(party):
    s = party.state
    for npc in s.get("npcs", {}).values():
        raw = npc.get("routine")
        if not raw or "schedule" in npc or "plan" in npc or not isinstance(raw, str):
            continue
        try:
            if raw in {"auto", "clear"}:
                continue
            assign(s, "", npc, raw)
        except ValueError:
            continue
        npc["location"] = current(party, npc, party.total())
