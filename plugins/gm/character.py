"""Character details, spoken languages, equipment, jobs and campaign records."""

import re

from . import (
    alarms,
    appearance,
    barter,
    daily,
    economy,
    employment,
    factions,
    guidance,
    inventory,
    investigation,
    npc_cards,
    quests,
    wardrobe,
    wear,
)
from . import languages as speech
from .campaigns import Party, checked, public
from .table import BACKSTORY_LIMIT, TRAITS, name, require


def languages(s, hero):
    enabled = daily.enabled(s, "languages")
    world, near, local = speech.scene(Party(s))
    present = {n.name for n in Party(s).near_npcs()}
    lost = dict(speech.strangers(world, hero["name"], near, local)) if enabled else {}
    return {
        "barrier": enabled,
        "known": hero.get("languages", []),
        "learning": [
            {"lang": k, "level": v} for k, v in hero.get("learning", {}).items()
        ],
        "near": [
            {"name": n, "langs": row.get("languages", []), "lost": n in lost}
            for n, row in s["npcs"].items()
            if n in present
        ],
    }


def describe(s, hero, lines):
    labels = lines["panel"]
    master = lines["master"]
    party = Party(s)
    era = party.era()
    alarm = hero.get("alarm", "")
    wake = alarms.next_wake(party, hero)
    if wake and wake["at"] - party.total() <= 720:
        alarm = wake["time"]
    coins = era in economy.COIN and not barter.active(s)
    currency = s.get("economy", {}).get("unit") or s.get("currency", "")
    currency = economy.SYMBOLS.get(currency, currency)
    return {
        "party_life": {
            **guidance.info(s, master),
            "stash": hero.get("stash", []),
            "dirty": wardrobe.laundry(s, hero),
            "alarm": alarm,
            "debt": s.get("debt", 0),
            "jobs": [
                {"name": job["name"], "place": job["site"]}
                for job in employment.contracts(s) if "quit" in s["actions"]
            ],
            "triggers": [
                {"text": v["что"], "id": v["id"]}
                for v in s["simulation"]["deadlines"]
                if "id" in v
            ],
        },
        "edit": {
            **appearance.describe(s, hero, master),
            "era_labels": master["eras"],
            "era": era,
            "eras": ["фэнтези", "старина", "современность", "будущее"],
            "coins": coins,
            "barter_label": labels["barter"] if barter.active(s) else "",
            "currency": currency,
            "fiats": [] if coins or barter.active(s) else list(economy.FIATS),
            "d20": bool(s.get("d20")),
            "items": [n for n, v in hero["bag"].items() if v],
            "npcs": [
                dict(
                    npc_cards.editor(n, npc),
                    identity_knows=n in hero.get("known_by", []),
                    identity_call=hero.get("identity", "") if n in hero.get("known_by", []) else "",
                )
                for n, npc in s["npcs"].items()
            ],
            "stash": hero.get("stash", []),
            "langs": languages(s, hero),
            "habits": hero.get("habits", []),
        },
        "hero_details": {
            "debug": [
                {"key": k, "label": labels[k]} for k in ("time", "story", "systems")
            ],
            "traits": hero.get("traits", {}),
            "body": hero.get("conditions", {}),
            "form": hero.get("features", {}),
            **{k: hero.get(k, "") for k in ("status", "aka", "look", "pose", "makeup", "backstory")},
        },
    }


def npc(s, data, number):
    who = name(data.get("name", ""))
    op = data["op"]
    target = s["npcs"].get(who)
    if op == "npc" and data.get("add") == 1:
        require(not target and who not in (s["name"], *s.get("heroes", {})))
        target = {"motive": "", "trust": 0, "location": s["location"]}
        s["npcs"][who] = target
    require(target)
    target.pop("introduced", None)
    if op == "npcwants":
        value = public(checked(data.get("value"), 300))
        target["wants"] = target["motive"] = "" if value in npc_cards.CLEAR else value
    elif op == "npccard":
        if barter.active(s):
            require(npc_cards.resolve(data.get("field")) != "кошелёк")
        if npc_cards.resolve(data.get("field")) == "занятие":
            from . import npc_activity

            npc_activity.set_task(s, who, data.get("value"))
        else:
            npc_cards.apply(
                target, data.get("field"), data.get("value"), home=s["location"]
            )
    elif op == "birthday":
        value = checked(data.get("value"), 32)
        if value in npc_cards.CLEAR:
            target.pop("birthday", None)
        else:
            target["birthday"] = npc_cards.birthday(value)
    elif data.get("delete") == 1:
        for member in (s, *s.get("heroes", {}).values()):
            member.get("kinship", {}).pop(who, None)
            member.get("relations", {}).pop(who, None)
            member.get("declined_kin", {}).pop(who, None)
            member.get("_family_notes", {}).pop(who, None)
            channel = member.get("channel", {})
            if channel.get("rival", {}).get("name") == who:
                del channel["rival"]
            member.get("_seen_looks", {}).pop(who, None)
            if who in member.get("known_by", []):
                member["known_by"].remove(who)
        from . import knowledge, rumors

        s.get("family_aid", {}).pop(who, None)
        knowledge.drop(s["ledger"], who)
        rumors.drop(s, who)
        if "visits" in s:
            s["visits"] = [v for v in s["visits"] if v["name"] != who]
        s.get("absent", {}).pop(who, None)
        s.get("seen", {}).pop(who, None)
        if who in s.get("company", {}).get("names", []):
            s["company"]["names"].remove(who)
        s.get("_attitude_echo", {}).pop(who, None)
        del s["npcs"][who]
    else:
        require(
            any(k in data for k in ("key", "value", "delta", "who", "bond", "points"))
            or data.get("add") == 1
        )
        if "key" in data:
            flag = data["key"]
            require(type(flag) is bool or flag == "toggle")
            target["key"] = not target.get("key") if flag == "toggle" else flag
        if "points" in data:
            from . import attitudes

            require("value" not in data and "delta" not in data)
            attitudes.set_points(target, number(data["points"], -100, 100))
        if "value" in data:
            target["trust"] = number(data["value"], -10, 10)
        if "delta" in data:
            target["trust"] = min(
                10, max(-10, target["trust"] + number(data["delta"], -20, 20))
            )
        for k in ("who", "bond"):
            if k in data:
                target["role" if k == "who" else k] = public(checked(data[k], 240))


def edit_habit(hero, data, number, labels):
    from .hero_habits import LIMIT, TIMES, matches

    rows = hero.setdefault("habits", [])
    if data.get("add") == 1:
        require(data.get("when") in TIMES and len(rows) < LIMIT)
        what = name(data.get("what"), 240)
        require(not matches(rows, data["when"], what, labels))
        rows.append(
            {
                "when": data["when"],
                "what": what,
                "source": "manual",
                "on": True,
            }
        )
        change, habit = "added", rows[-1]
    else:
        i = number(data.get("index"), 0, len(rows) - 1)
        habit = rows[i]
        if data.get("delete") == 1:
            change = "removed"
            removed = rows.pop(i)
            if removed.get("training"):
                hero.setdefault("declined_training", {})[removed["training"]] = removed[
                    "canon"
                ]
        else:
            habit["on"] = not habit.get("on", True)
            change = "enabled" if habit["on"] else "disabled"
    for i, row in enumerate(rows):
        row["index"] = i
    return change, habit


def change(s, hero, data, number):
    op = data["op"]
    raw = data.get("value")
    if op in appearance.OPS:
        appearance.change(s, hero, data)
    elif op in ("npc", "npcwants", "npccard", "birthday"):
        npc(s, data, number)
    elif op == "trait":
        key = name(data.get("name"))
        require(key in TRAITS)
        hero.setdefault("traits", {})[key] = number(raw, -10, 10)
    elif op == "story":
        handler = {
            "задание": quests,
            "зацепка": investigation,
            "фракция": factions,
        }.get(data.get("kind"))
        require(handler and handler.record(Party(s), name(raw, 500)))
    elif op == "item":
        key = name(data.get("name"))
        if data.get("drop") == 1:
            inventory.drop(hero, key)
        else:
            inventory.give(s, hero, key)
    elif op == "stash":
        stash = hero.setdefault("stash", [])
        key = name(data.get("name"))
        if data.get("drop") == 1:
            stash.remove(key)
        else:
            require(len(stash) < inventory.WARDROBE_CAP)
            stash.append(key)
    elif op == "lang":
        target = s["npcs"].get(data["name"]) if data.get("name") else hero
        require(target)
        value = name(raw, 180)
        languages = target.setdefault("languages", [])
        if value[0] in "+-":
            key = name(value[1:])
            if value[0] == "-":
                languages.remove(key)
            elif key not in languages:
                languages.append(key)
        else:
            target["languages"] = list(
                dict.fromkeys(name(x) for x in re.split(r"[,;、，；]", value))
            )
    elif op == "langlvl":
        hero.setdefault("learning", {})[name(data.get("name"))] = number(raw)
    elif op == "text":
        key = data.get("field")
        require(key in ("role", "status", "aka", "look", "pose", "makeup", "backstory"))
        value = public(checked(raw, BACKSTORY_LIMIT if key == "backstory" else 500))
        if key == "aka":
            hero.pop("former_names", None)
        hero[key] = "" if value == "-" and key != "role" else value
        if key == "makeup":
            wear.reset_face(hero, "makeup")
    elif op == "era":
        s["era"] = name(raw, 80)
        economy.sync_era(Party(s))
    elif op == "currency":
        require(not barter.active(s) and Party(s).era() not in economy.COIN)
        unit = name(raw, 12)
        economy.denominate(s, Party(s).era(), economy.SYMBOLS.get(unit, unit))
    elif op == "identity":
        hero[op] = "" if raw == "по телу" else name(raw)
    elif op == "d20":
        s["d20"] = not s.get("d20", False)
    else:
        raise ValueError("unknown operation")
