"""Adapt campaign state to the desktop sheets without changing the stored world."""

from . import (
    barter,
    correspondence,
    daily,
    economy,
    hobbies,
    illness,
    mailbox,
    trauma,
    wear,
    workshop,
)
from .timeline import timeline


def message(party, verb, arg, lines):
    return correspondence.post(party, verb, arg, mailbox.view(party.state, party.era(), lines))


def cards(s, hero, labels):
    sim = s["simulation"]
    book = sim.get("datebook")
    events = book["week"] + book["later"] + book["distant"] if book else (
        sim["agenda"] + [r["что"] for r in sim["deadlines"]]
    )
    clinic = clinic_card(s, labels)
    needs = daily.needs(hero)
    hero_wallet = economy.label(s, str(hero["coins"]))
    status = [f"{k} · {v}" for k, v in hero.get("conditions", {}).items()]
    status.extend(wear.status(hero, labels["wear"]))
    injuries = list(trauma.lines(hero.get("injuries", []), sim["minutes"], labels))
    status.extend(injuries)
    if hobby := hobbies.describe(s, hero, labels):
        status.append(hobby)
    if hero["name"] == s["name"]:
        hero_wallet += f" · {labels['account']} {sim['account']} · {labels['debt']} {sim['debt']}"
        if sim.get("ward"):
            status.append(clinic["status"] + " · " + clinic["remaining"])
        if sim.get("job"):
            status.append(f"{sim['job']['name']} · {sim['job']['site']}")
        if sim.get("disease"):
            case = sim["disease"]
            status.append(illness.describe(case["что"], case["стадия"], labels["health"]))
        if dilemmas := s.get("dilemmas"):
            status.extend("⚠ " + item["title"] for item in dilemmas["open"])
            status.extend("✓ " + item["title"] + " · " + item["outcome"] for item in dilemmas["closed"])
        if s.get("justice"):
            status.extend(s["justice"]["summary"].splitlines())
    quick = []

    def add(verb, label, test=True):
        if test and verb.split()[0] in s["actions"]:
            quick.append({"label": label, "text": verb})

    add("heal", labels["heal"], hero.get("bleed") or (
        hero.get("bag", {}).get("bandage") and trauma.untreated(hero)
    ))
    if clinic["actions"]:
        add("hospital", clinic["actions"][0]["label"])

    add("serve", labels["serve"], s["custody"])
    if barter.active(s):
        hero_wallet = ""
    for key, offer in s.get("justice", {}).get("choices", {}).items():
        if key != "bribe":
            title = offer["label"]
            if key == "fine":
                title += " · " + s["justice"]["fine_label"]
            add("court " + key, title)
    add("eat", labels["eat"], s["hunger"] and s["bag"].get("ration"))
    add("drink", labels["drink"], needs["жажда"] >= 55)
    add("work", labels["work"])
    if not s.get("initiative"):
        for spell, record in list(hero.get("spells", {}).items())[:4]:
            add("cast " + spell, f"✦ {spell} · {record['cost']} MP")
    add("buy", labels["buy"], s["bag"].get("ration", 0) < 8)
    return {
        "clinic": clinic,
        "workshop": workshop.card(s, labels),
        "journal_status": labels["journal_status"],
        "hero_details": {
            "alerts": (s.get("education_alerts", []) + s.get("work_alerts", []))[:3],
            "wallet": {"line": hero_wallet},
            "state": status,
            "injury_lines": injuries,
            "needs": [{"name": k, "value": v} for k, v in needs.items()],
        },
        "clocks": [
            {"name": k, "filled": v["progress"], "size": v["size"]}
            for k, v in s.get("clocks", {}).items()
        ],
        "clues": s.get("evidence", []),
        "factions": s["groups"],
        "weather": labels.get("weather", {}).get(sim["weather"], sim["weather"]),
        "events": events,
        "quick_moves": quick,
        **timeline(s, labels["timeline"]),
        "progress": [
            {"имя": labels["xp"], "ступень": s["level"], "заметка": str(s["xp"]) + " XP"}
        ],
        "moment": {
            "locked": {"время": labels["locked"] if s.get("initiative") else ""}
        },
    }


def clinic_card(state, labels):
    import json

    def quote(command, *amounts):
        return json.dumps(
            [state.get("created_at"), state["name"], state["revision"], command, *amounts],
            separators=(",", ":"),
        )

    from . import bank, hospital
    from .campaigns import Party

    party = Party(state)
    facility = labels["facilities"][party.era()]
    ward = state["simulation"].get("ward")
    card = {
        "title": labels["clinic"], "status": facility if ward else "",
        "actions": [], "hosp": [],
    }
    if ward:
        if ward.get("intensive"):
            card["status"] += " · " + labels["intensive"]
        remaining = max(0, ward["until"] - state["simulation"]["minutes"])
        hours, minutes = divmod(remaining, 60)
        card["remaining"] = f"{labels['remaining']} · {hours:02}:{minutes:02}"
        if remaining and "wait" in state["actions"]:
            minutes = min(1440, remaining)
            card["wait"] = {
                "quote": quote("clinic_wait", ward["until"], minutes),
                "minutes": minutes,
                "label": labels["until_discharge" if remaining <= 1440 else "wait_day"],
            }
        return card
    funds = bank.funds(party, party.actor)
    for days, tag in ((0, "hospital"), (1, "admit_one"), (2, "admit")):
        verb = "admit" if days else "hospital"
        if verb not in state["actions"]:
            continue
        items, cost = hospital.quote(party, days)
        if not items:
            continue
        due = max(0, cost - funds)
        label = f"{labels[tag]} · {cost}" if cost else labels[tag]
        if due:
            label += f" · {labels['due']} +{due}"
        key = f"admit {days}" if days else verb
        card["hosp" if days else "actions"].append({
            "key": key, "quote": quote(key, cost, due),
            "label": label, "price": cost, "debt": due,
        })
    return card


def confirmed_treatment(state, hero, command, quote, lines):
    """Rebuild the selected patient's offer under the turn lock."""
    from copy import deepcopy
    import json

    from . import campaigns
    from .actors import select

    if not hero or not isinstance(quote, str) or not quote:
        return None
    selected = deepcopy(state)
    select(selected, hero)
    view = json.loads(campaigns.view(selected, selected=True, lines=lines))
    card = clinic_card(view, lines["panel"])
    if command == "clinic_wait":
        wait = card.get("wait")
        if wait and quote == wait["quote"]:
            return f"wait {wait['minutes']}m"
    else:
        for offer in card["actions"] + card["hosp"]:
            if command == offer["key"] and quote == offer["quote"]:
                return command
    return None
