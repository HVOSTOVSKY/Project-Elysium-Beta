"""Schedule one-time events against the game clock."""

from __future__ import annotations

KEY = "таймеры"
NOTICE = 180


def visible(party):
    now = party.total()
    return sorted(
        (row for row in items(party.world()) if not row.get("скрытый") and row["до"] > now),
        key=lambda row: row["до"],
    )


def notice(party, lines):
    if "deadlines" in party.state.get("disabled", ()):
        return None, ""
    now = party.total()
    for row in visible(party):
        due = row["до"]
        if due - now <= NOTICE:
            label = lines["move_deadline"] + " · " + row["что"]
            return due, lines["datebook"]["soon"].format(minutes=due - now, event=label)
        break
    return None, ""


def items(world: dict) -> list[dict]:
    return [dict(x) for x in (world or {}).get(KEY) or []]


def _store(party, data: list[dict]) -> None:
    world = party.world()
    world[KEY] = data[-15:]
    party.set_world(world)


def _now(party) -> int:
    now = party.time_now()
    return now.total() if now else 0


def add(party, what: str, minutes: int, *, hidden: bool = False) -> None:
    data = items(party.world())
    used = {row.get("id") for row in data}
    key = max(1, party.state["turn"])
    while key in used:
        key += 1
    data.append(
        {
            "id": key,
            "что": what[:80],
            "до": _now(party) + max(30, int(minutes)),
            "скрытый": bool(hidden),
            "день_создан": _now(party) // 1440,
        }
    )
    _store(party, data)


def on_time(
    party, hero, old: int, new: int, slept: bool = False, *, labels=None
) -> list[str]:
    data = items(party.world())
    if not data:
        return []

    left, notes = ([], [])
    for item in data:
        due = int(item.get("до") or 0)
        if due and old < due <= new:
            label = labels["deadline"] if labels else "Срок истёк"
            notes.append(f"{label} · {item.get('что')}")
        elif due > new:
            left.append(item)
    if len(left) != len(data):
        _store(party, left)
    return notes
