"""Import active injuries, ordinary illness and paid stays without clinical notes or history."""

from plugins.gm import effects, hospital, illness
from plugins.gm.campaigns import Party
from plugins.gm.table import name, require
from tools.campaign_finance import number


def restore_injuries(actor, record, now):
    require(isinstance(record, dict))
    rows = record.get("травмы", [])
    require(isinstance(rows, list) and len(rows) <= 64)
    for row in rows:
        require(isinstance(row, dict) and type(row.get("уход", False)) is bool)
        entry = hospital.injury(
            name(row.get("часть"), 60),
            number(row, "тяжесть", None, 1, 3),
            number(row, "с", None, 0, now),
            care=row.get("уход", False),
        )
        if entry["until"] > now:
            actor.setdefault("injuries", []).append(entry)


def restore_effects(actor, record, now):
    active = {}
    for key, kind in (("хмель", "alcohol"), ("вещества", "substance")):
        if key not in record:
            continue
        row = record[key]
        require(isinstance(row, dict))
        level = number(row, "уровень", None, 0, 3)
        since = number(row, "с", None, 0, now)
        peak = number(row, "пик", level, level, 3) if kind == "alcohol" else level
        if level:
            active[kind] = {"level": level, "since": since, "peak": peak}
    if "похмелье" in record:
        start = number(record, "похмелье", None, 0, now)
        active["hangover_until"] = start + effects.HANGOVER
    if active and actor.get("race") != "android" and actor["hp"] > 0:
        actor["intoxication"] = active
        effects.advance(actor, now)


def restore(state, world):
    cases = world.get(illness.KEY, {})
    admissions = world.get("госпиталь", {})
    require(isinstance(cases, dict) and isinstance(admissions, dict))
    health = world.get("здоровье", {})
    require(isinstance(health, dict))
    party = Party(state)
    now = party.total()
    for actor in (state, *state["heroes"].values()):
        who = actor["name"]
        record = health.get(who, {})
        restore_injuries(actor, record, now)
        restore_effects(actor, record, now)
        if who in cases:
            disease = cases[who]
            require(
                isinstance(disease, dict) and disease.get("стадия") in illness.STAGES
            )
            state["ledger"].setdefault(illness.KEY, {})[who] = {
                "что": name(disease["что"], 60),
                "стадия": disease["стадия"],
                "с": number(disease, "с", None, 1, party.day),
                "тяжесть": number(disease, "тяжесть", None, 1, 3),
            }
        entry = admissions.get(who, {})
        require(isinstance(entry, dict))
        if "случай" not in entry:
            continue
        stay = entry["случай"]
        require(
            isinstance(stay, dict) and stay.get("вид") in ("стационар", "реанимация")
        )
        start = number(stay, "с", None, 0, now)
        end = number(stay, "до", None, now + 1, start + 30 * hospital.DAY)
        days, fraction = divmod(end - start, hospital.DAY)
        require(not fraction and actor["hp"] > 0)
        actor["ward"] = {
            "place": hospital.PLACE[party.era()],
            "days": days,
            "until": end,
            "fee": number(stay, "счёт"),
            "items": [],
            "intensive": stay["вид"] == "реанимация",
        }
