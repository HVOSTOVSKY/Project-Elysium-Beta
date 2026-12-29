"""Track medical costs, hospital stays and discharge in game time."""

from __future__ import annotations

from . import barter, economy

DAY = 1440
HEAL_DAYS = {1: 2, 2: 7, 3: 21}

PLACE = {
    "фэнтези": "лечебница при храме",
    "старина": "казённая больница",
    "современность": "госпиталь",
    "будущее": "медблок с автодоктором",
}

CURE_ILL = {"простуда": 200, "отравление": 350, "грипп": 500}

CHRONIC_FEE = 800

HURT_FEE = {1: 150, 2: 600, 3: 2500}

INTAKE_FEE = 400


def injury(part, severity, start, *, care=False, turn=None):
    span = HEAL_DAYS[severity] * DAY
    return {
        "part": part,
        "severity": severity,
        "turn": turn,
        "care": care,
        "until": start + (span // 2 if care else span),
    }


def injury_penalty(actor, trait):
    if trait not in ("тело", "ловкость"):
        return 0
    grade = max((i["severity"] for i in actor.get("injuries", ())), default=0)
    return -min(2, grade)


def recover(actor, now):
    """Retire only timed injuries and their own wound markers."""
    active = []
    for row in actor.get("injuries", ()):
        if "until" not in row or row["until"] > now:
            active.append(row)
        elif row["turn"] is not None and row["turn"] in actor["wounds"]:
            actor["wounds"].remove(row["turn"])
    if "injuries" in actor:
        actor["injuries"] = active


def price_of(party, amount):
    if barter.active(party.state):
        return 0
    factor = {"будущее": 0.8, "фэнтези": 1.2}.get(party.era(), 1.0)
    return economy.price(party.state, max(50, round(amount * factor)))


def bill_for(party):
    from . import illness

    s = party.state
    case = illness.state(party, s["name"])
    items = []
    if case:
        cost = (
            CHRONIC_FEE
            if case["стадия"] == "хроника"
            else CURE_ILL.get(case["что"], 300)
        )
        items.append((case["что"], price_of(party, cost * case.get("тяжесть", 1))))
    for injury in s.get("injuries", []):
        items.append((injury["part"], price_of(party, HURT_FEE[injury["severity"]])))
    if s["wounds"] and not s.get("injuries"):
        items.append(("wounds", price_of(party, HURT_FEE[1] * len(s["wounds"]))))
    if not items and (s["hp"] < s["max_hp"] or s["illness"] or s["bleed"]):
        items.append(("care", price_of(party, HURT_FEE[1])))
    return items, sum(total for _, total in items)


def restore(party, patient=None):
    from . import illness

    s = party.state if patient is None else patient
    illness.clear(party, s["name"])
    s.update(
        hp=s["max_hp"], illness=0, bleed=0, wounds=[], injuries=[], bleed_minutes=0
    )


def quote(party, days):
    items, cost = bill_for(party)
    if cost and days:
        cost += price_of(party, INTAKE_FEE) * days
    return items, cost


def treat(party, lines, days=0):
    items, cost = quote(party, days)
    s = party.state
    if not items or s.get("ward") or not 0 <= days <= 30:
        raise ValueError("invalid admission")
    if days:
        s["ward"] = {
            "until": party.total() + days * DAY,
            "days": days,
            "items": items,
            "place": PLACE[party.era()],
            "fee": cost,
            "intensive": any(i["severity"] >= 3 for i in s.get("injuries", [])),
        }
        s.update(bleed=0, hunger=0, bleed_minutes=0)
    else:
        restore(party)
    if barter.active(s):
        return lines["panel"]["facilities"][party.era()]
    party.bill(cost, "admit" if days else "hospital")
    return f"{lines['panel']['facilities'][party.era()]} · {cost}"


def bed_penalty(actor, trait):
    ward = actor.get("ward")
    if not ward or trait not in ("тело", "ловкость"):
        return 0
    if ward.get("intensive"):
        return -3 if trait == "тело" else -2
    return -1


def injury_clock(state, old, minutes, verb, infection):
    """Only pre-existing, untreated wounds accrue damage during this interval."""
    if not minutes:
        return
    boundary = state["hour"] // 6 > old["hour"] // 6
    # The current move is the fourth only after three retained moves since injury.
    # Undo advances the revision but removes moves from this history.
    history = old["history"]
    third_previous_turn = history[-3]["turn"] if len(history) >= 3 else None
    for hero in (state, *state.get("heroes", {}).values()):
        if hero.get("dead") or hero.get("ward"):
            continue
        current = hero is state
        before = old if current else old.get("heroes", {}).get(hero["name"], {})
        if before.get("ward") or (current and verb in {"hospital", "admit"}):
            continue
        if boundary and infection and not (current and verb == "eat"):
            if (
                hero.get("wounds")
                and third_previous_turn is not None
                and hero["wounds"][0] < third_previous_turn
            ):
                hero["illness"] = min(3, hero.get("illness", 0) + 1)
            hero["hp"] -= hero.get("illness", 0)
        if before.get("bleed") and hero.get("bleed"):
            ticks, hero["bleed_minutes"] = divmod(
                before.get("bleed_minutes", 0) + minutes, 60
            )
            hero["hp"] -= hero["bleed"] * ticks
        hero["hp"] = max(0, hero["hp"])


def tick(party, old, new, lines, *, patient=None):
    from . import illness

    s = party.state if patient is None else patient
    recover(s, new)
    ward = s.get("ward")
    if not ward:
        return []
    s["hunger"] = 0
    if new >= ward["until"]:
        restore(party, s)
        del s["ward"]
        era = next((k for k, v in PLACE.items() if v == ward["place"]), None)
        facility = lines["panel"]["facilities"].get(era, ward["place"])
        prefix = s["name"] + " · " if party.state.get("heroes") else ""
        return [f"{prefix}{lines['discharge']} · {facility}"]
    if new // DAY > old // DAY:
        s["hp"] = min(s["max_hp"], s["hp"] + 5)
        if illness.state(party, s["name"]).get("стадия") not in ("инкубация", "остро"):
            return []
        note = illness.treat(
            party, s["name"], day=new // DAY + 1, labels=lines["panel"]["health"]
        )
        return [note] if note else []
    return []
