"""Track illness stages, treatment and penalties to character checks."""

from __future__ import annotations

DAY = 1440

KEY = "болезни_обычные"

STAGES = ("инкубация", "остро", "затихает", "хроника")

INCUBATION_DAYS = 1

ACUTE_DAYS = 2

LINGER_DAYS = 2


def state(party, name: str) -> dict:
    raw = (party.world().get(KEY) or {}).get(name)
    return dict(raw) if isinstance(raw, dict) else {}


def all_ill(party) -> dict[str, dict]:
    raw = party.world().get(KEY) or {}
    return {str(k): dict(v) for k, v in raw.items() if isinstance(v, dict)}


def clear(party, name: str) -> None:
    _store(party, name, None)


def _store(party, name: str, data: dict | None) -> None:
    world = party.world()
    every = dict(world.get(KEY) or {})
    if data:
        every[name] = data
    else:
        every.pop(name, None)
    if every:
        world[KEY] = every
    else:
        world.pop(KEY, None)
    party.set_world(world)


def _day(party) -> int:
    now = party.time_now()
    return int(getattr(now, "day", 1) or 1)


def describe(what, stage, labels):
    return f"{what} · {labels.get(stage, stage) if labels else stage}"


def catch(party, name: str, what: str, severity: int = 1, *, labels=None) -> list[str]:
    cur = state(party, name)
    if cur:
        return []
    what = what.strip().casefold()
    if not what:
        return []
    severity = max(1, min(3, int(severity)))
    _store(
        party,
        name,
        {
            "что": what[:60],
            "стадия": "инкубация",
            "тяжесть": severity,
            "с": _day(party),
        },
    )
    return [name + " · " + describe(what, "инкубация", labels)]


def treat(
    party, name: str, *, day: int | None = None, chronic: bool = True, labels=None
) -> str:
    cur = state(party, name)
    stage = cur.get("стадия")
    if stage in ("инкубация", "остро"):
        cur.update({"стадия": "затихает", "с": _day(party) if day is None else day})
        _store(party, name, cur)
        return name + " · " + describe(cur["что"], "затихает", labels)
    if stage == "затихает" or (stage == "хроника" and chronic):
        _store(party, name, None)
        return name + " · " + describe(cur["что"], "выздоровление", labels)
    return ""


def on_time(
    party, hero, old: int, new: int, slept: bool = False, *, labels=None
) -> list[str]:
    cur = state(party, hero.name)
    day = new // DAY + 1
    if not cur or day <= old // DAY + 1:
        return []
    severity = max(1, min(3, int(cur.get("тяжесть", 1))))
    start = int(cur.get("с", day))
    phases = {
        "инкубация": (INCUBATION_DAYS, "остро"),
        "остро": (ACUTE_DAYS * severity, "хроника" if severity == 3 else "затихает"),
        "затихает": (LINGER_DAYS, ""),
    }
    out: list[str] = []
    while phase := phases.get(cur.get("стадия", "")):
        duration, next_stage = phase
        if day < start + duration:
            break
        start += duration
        cur.update({"стадия": next_stage, "с": start})
        out.append(
            hero.name
            + " · "
            + describe(cur["что"], next_stage or "выздоровление", labels)
        )
    if out:
        _store(party, hero.name, cur if cur["стадия"] else None)
    return out


def penalty(party, hero, trait: str) -> int:
    cur = state(party, hero.name)
    if cur.get("стадия") == "хроника":
        return -1 if trait in ("тело", "ловкость") else 0
    if not cur or cur.get("стадия") != "остро":
        return 0
    severity = max(1, min(3, int(cur.get("тяжесть", 1))))
    if trait in ("ум", "тело", "ловкость", "дух"):
        return -severity
    return 0
