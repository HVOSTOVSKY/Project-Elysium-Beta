"""Personal obligations and recurring calendar dates for a campaign."""

import zlib

from . import daily
from .dates import LENGTHS

KEY = "долги"


def items(world: dict) -> list[dict]:
    rows = (world or {}).get(KEY)
    if not isinstance(rows, list):
        return []
    return [
        dict(row)
        for row in rows
        if isinstance(row, dict)
        and isinstance(row.get("кто"), str)
        and isinstance(row.get("что"), str)
    ]


def _for_hero(rows: list[dict], hero) -> list[dict]:
    return [
        row
        for row in rows
        if not row.get("герой") or hero is None or row["герой"] == hero.name
    ]


def _store(party, data: list[dict]) -> None:
    world = party.world()
    if data:
        world[KEY] = data[-20:]
    else:
        world.pop(KEY, None)
    party.set_world(world)


def _day(party) -> int:
    now = party.time_now()
    return now.day if now else 0


def add(party, who: str, what: str, *, she_owes: bool = True, hero=None) -> bool:
    who, what = (who.strip()[:60], what.strip()[:80])
    if not who or not what:
        return False
    data = items(party.world())
    row = {
        "кто": who,
        "что": what,
        "кому": "героиня" if she_owes else who,
        "день": _day(party),
    }
    if hero is not None:
        row["герой"] = hero.name
    if any(

            all(old.get(key) == row.get(key) for key in ("кто", "что", "кому"))
            for old in _for_hero(data, hero)

    ):
        return False
    data.append(row)
    _store(party, data)
    return True


def date_of(name: str) -> str:
    n = zlib.crc32(name.strip().lower().encode()) % 365
    for month, days in enumerate(LENGTHS, 1):
        if n < days:
            return f"{n + 1:02d}.{month:02d}"
        n -= days
    return "01.01"


def birthday_rows(s):
    members = {s["name"]: s, **s.get("heroes", {}), **s["npcs"]}
    return {who: row.get("birthday") or date_of(who) for who, row in members.items()}


def perform(party, verb, arg):
    state = party.state
    who, _, what = arg.partition("|")
    who, what = who.strip(), what.strip()
    if verb == "birthday":
        actor = (
            state
            if who == state["name"]
            else state.get("heroes", {}).get(who) or state["npcs"].get(who)
        )
        if not actor:
            raise ValueError("unknown birthday")
        from .npc_cards import birthday

        actor["birthday"]=birthday(what)
        return who + " · " + actor["birthday"]
    npc = state["npcs"].get(who)
    if (
        not npc
        or who not in {n.name for n in party.near_npcs()}
        or not 1 <= len(who) <= 60
        or not 1 <= len(what) <= 80
    ):
        raise ValueError("invalid promise")
    rows = items(party.world())
    if verb == "fulfill":
        found = [
            r
            for r in _for_hero(rows, party.actor)
            if r["кто"] == who and r["что"] == what
        ]
        if len(found) != 1:
            raise ValueError("ambiguous or unknown promise")
        rows.remove(found[0])
        _store(party, rows)
        if found[0]["кому"] == "героиня":
            npc["trust"] = min(10, npc["trust"] + 1)
            state["reputation"] = min(100, state["reputation"] + 1)
    elif (
        len(rows) >= 20
        or any(r["кто"] == who and r["что"] == what for r in rows)
        or not add(party, who, what, she_owes=verb == "promise", hero=party.actor)
    ):
        raise ValueError("duplicate or full ledger")
    return who + " · " + what


def tick(party, start, lines):
    old = start // 1440 + 1
    if old >= party.day:
        return []
    events = []
    if daily.enabled(party.state, "calendar"):
        cal = party.calendar()
        birthdays = birthday_rows(party.state)
        for day in range(old + 1, party.day + 1):
            d, m, _ = cal.date(day)
            events.extend(
                lines["move_birthday"] + " · " + who
                for who, bday in birthdays.items()
                if bday == f"{d:02d}.{m:02d}"
            )
    if daily.enabled(party.state, "favors"):
        rows = items(party.world())
        for row in _for_hero(rows, party.actor):
            if (
                row["кому"] == "героиня"
                and party.day - row.get("напомнили", row["день"]) >= 3
            ):
                row["напомнили"] = party.day
                events.append(
                    lines["move_promise"] + " · " + row["кто"] + " · " + row["что"]
                )
        if rows:
            _store(party, rows)
    return events
