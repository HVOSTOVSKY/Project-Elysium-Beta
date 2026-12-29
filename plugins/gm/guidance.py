"""Campaign direction, cast and history derived from the selected table."""

import re

from . import (
    academy,
    agenda,
    appraisals,
    barter,
    career,
    chronicle,
    daily,
    employment,
    factions,
    family_records,
    harvest,
    hearsay,
    hobbies,
    household,
    housing,
    investigation,
    knowledge,
    leisure,
    market,
    membership,
    neighborhood,
    meetings,
    npc_cards,
    npc_dialogue,
    npc_mood,
    party_memory,
    payers,
    pets,
    quests,
    retrofit,
    school_records,
    social_graph,
    story_setup,
    surnames,
    topic,
    workshop,
)
from .campaigns import Party, checked, public
from .table import name, require

CONDUCT = {
    **story_setup.METHODS,
    "voice": (
        "Голос ведущей",
        {
            "brief": "Короткие сцены",
            "dialogue": "Больше диалогов",
            "details": "Предметные детали",
            "coarse": "Грубая речь по характеру персонажа",
        },
    ),
    "stakes": (
        "Последствия",
        {
            "pressure": "Ограниченное время",
            "survival": "Дефицит ресурсов",
            "investigate": "Улики и противоречия",
            "morals": "Неоднозначный выбор",
        },
    ),
    "rhythm": (
        "Темп",
        {
            "quiet": "Передышки между событиями",
            "active": "Инициатива персонажей",
            "routes": "Несколько путей к цели",
        },
    ),
}
STYLES = {k: v for _, choices in CONDUCT.values() for k, v in choices.items()}
PRESETS = {
    **{k: (v, items.split()) for k, (v, items) in story_setup.PROFILES.items()},
    "mystery": ("Детектив", ["details", "investigate", "routes", "active"]),
    "journey": ("Путешествие", ["dialogue", "details", "quiet", "routes"]),
    "siege": ("Осада", ["brief", "pressure", "survival", "morals"]),
    "street": ("Городская драма", ["dialogue", "coarse", "morals", "active"]),
}
THEMES = {
    "storm": "Буря и наводнение",
    "siege": "Осада",
    "plague": "Эпидемия",
    "crime": "Криминал",
    "politics": "Политика и фракции",
    "expedition": "Экспедиция",
    "trade": "Торговля",
    "debt": "Долги",
    "hospital": "Госпиталь",
    "magic": "Магия",
    "mystery": "Детектив",
    "friends": "Дружба",
    "betrayal": "Предательство",
    "recovery": "Восстановление",
    "survival": "Выживание",
    "guild": "Гильдии",
    "rescue": "Спасение",
    "travel": "Дорога",
    "heist": "Ограбление",
    "civic": "Городская жизнь",
    "craft": "Ремесло",
    "legends": "Легенды",
    "explore": "Исследование мира",
}
PEOPLE = {
    "none": (0, "Только те, кто в замысле"),
    "few": (3, "Пара знакомых к сюжету"),
    "town": (6, "Живой мир вокруг"),
}
ACTIONS = {
    "people_mode",
    "people_drop",
    "party_mode",
    "conduct_toggle",
    "conduct_preset",
    "conduct_reset",
    "theme_offer",
    "theme_find",
    "theme_toggle",
    "history_sync",
    "records",
    "tidy",
    "stash_drop",
}


def configure(s, *, people, themes, facts, conduct, model_cast, cast):
    require(type(model_cast) is bool)
    require(isinstance(people, str) and people in PEOPLE)
    for items, keys in ((themes, THEMES), (conduct, STYLES)):
        require(isinstance(items, list) and len(items) <= 64)
        require(all(isinstance(k, str) and k in keys for k in items))
    require(isinstance(facts, list) and len(facts) <= 60)
    notes = list(dict.fromkeys(name(v, party_memory.MAX_CLAIM) for v in facts))
    if notes:
        s["notes"] = [
            {"id": i, "subject": "", "note": v} for i, v in enumerate(notes, 1)
        ]
        s["note_id"] = len(notes)
    s["themes"] = list(dict.fromkeys(themes))
    defaults = PRESETS.get(s["style"], ("", []))[1]
    s["directions"] = story_setup.normalize([*defaults, *conduct])
    concept = " ".join(" ".join([s["world"], s["premise"], s["hero"], *notes]).split())
    s["population"] = "none" if story_setup.CLOSED_CAST.search(concept) else people
    if not model_cast:
        populate(s, s["population"], cast)


def direction(s):
    return {
        "participants": s.get("party_mode", "соло"),
        "methods": [key for key in s.get("directions", []) if key in STYLES],
        "motifs": [key for key in s.get("themes", []) if key in THEMES],
        "style": [STYLES[x] for x in s.get("directions", []) if x in STYLES],
        "themes": [THEMES[x] for x in s.get("themes", []) if x in THEMES],
    }


def story_controls(labels, chosen=()):
    return {
        "people_modes": [{"key": k, "label": labels["people"][k]} for k in PEOPLE],
        "preset": next(
            (k for k, (_, v) in PRESETS.items() if set(v) == set(chosen)), ""
        ),
        "presets": [
            {
                "key": k,
                "label": labels["presets"][k],
                "about": " · ".join(labels["styles"][i] for i in keys),
            }
            for k, (_, keys) in PRESETS.items()
        ],
        "conduct": [
            {
                "key": key,
                "title": labels["groups"][key],
                "items": [
                    {"key": k, "label": labels["styles"][k], "on": k in chosen}
                    for k in options
                ],
            }
            for key, (_, options) in CONDUCT.items()
        ],
    }


def info(s, labels):
    chosen = s.get("directions", [])
    return {
        "title": s.get("title") or s["world"],
        "mode": s.get("party_mode", "соло"),
        "mode_label": labels["group" if s.get("party_mode") == "компания" else "solo"],
        "people": s.get("population", "none"),
        **story_controls(labels, chosen),
        "themes": [
            {"key": k, "label": THEMES[k]} for k in s.get("themes", []) if k in THEMES
        ],
        "themes_all": False,
    }


def populate(s, mode, cast):
    require(mode in PEOPLE)
    s["population"] = mode
    people = s["npcs"]
    remaining = PEOPLE[mode][0] - len(people)
    for who, role, motive in cast:
        if remaining <= 0:
            break
        if (
            who in people
            or who == s["name"]
            or who in s.get("heroes", {})
            or who in s.get("enemies", {})
        ):
            continue
        people[who] = {
            "role": role,
            "location": s["location"],
            "motive": motive,
            "trust": 0,
            "introduced": True,
        }
        remaining -= 1
    return PEOPLE[mode][1]


def analysis(s, labels, hero=None):
    history = s.get("history", [])
    actions = {h["action"].split(" ", 1)[0] for h in history}
    goals = {
        "Первый переход": len(s["places"]) > 1,
        "Знакомство": bool(s["npcs"]),
        "Мастерская": "craft" in actions,
        "Сбережения": "deposit" in actions,
        "Разгадка": any(
            r.get("статус") == "подтверждена" for r in investigation.items(Party(s))
        ),
        "Держу слово": "fulfill" in actions,
    }
    recover = [
        k for k, ok in goals.items() if ok and k not in s.get("achievements", [])
    ]
    return {
        "conversation_messages": 2
        * sum(not h["action"].startswith(("gm_", "panel_")) for h in history),
        "history_entries": len(history),
        "canon_facts": sum(n["status"] == "confirmed" for n in daily.lore(s)),
        "visited_places": len(set(s["places"])),
        **retrofit.review(s, recover, labels, hero),
    }


def records(s, data, label, goods=None, *, education=None, games=None, guild=None, contacts=None, purchase_labels=None):
    raw = data.get("text")
    require(isinstance(raw, str) and 1 <= len(raw) <= 4096)
    lines = [line.strip() for line in raw.splitlines() if line.strip()]
    require(1 <= len(lines) <= 24)
    party = Party(s)
    receipts = []
    for line in lines:
        k, sep, value = re.sub("[:：]", ":", line, count=1).partition(":")
        require(sep)
        key = name(k).casefold()
        value = name(value, 500)
        if key == "фракция" and "|" not in value and value.casefold().partition(" ")[0] in {
            "создать", "вступить", "заслуга", "квест", "задание",
        }:
            require(guild)
            command = membership.spoken(party, line, guild)
            require(command)
            receipts.append(membership.perform(party, command.partition(" ")[2], guild))
        elif key in ("задание", "зацепка", "фракция"):
            handler = {
                "задание": quests,
                "зацепка": investigation,
                "фракция": factions,
            }[key]
            require(handler.record(party, value))
        elif key in workshop.KEYWORDS:
            require(daily.enabled(s, "crafting"))
            workshop.register(s, value, goods)
        elif key.partition(" ")[0] in leisure.RECORDS:
            require(games)
            receipts.append(leisure.record(party, k.strip(), value, games))
        elif key.partition(" ")[0] in surnames.FAMILY | surnames.DOCUMENTS:
            surnames.record(s, k, value, data.get("hero", ""))
        elif meetings.handles(key):
            meetings.record(s, key, value)
        elif npc_cards.handles(key):
            npc_cards.record(s, k, value, data.get("hero", ""))
        elif npc_dialogue.handles(key):
            npc_dialogue.record(party, k, value)
        elif key in npc_mood.NEARBY or key.partition(" ")[0] in npc_mood.RECORDS:
            npc_mood.record(party, k, value)
        elif key.partition(" ")[0] in knowledge.RECORDS:
            receipts.append(knowledge.record(party, k.strip().partition(" ")[2], value, contacts))
        elif key.partition(" ")[0] in social_graph.KEYS and social_graph.SEP.search(value):
            receipts.append(social_graph.record(party, k, value, data.get("hero", ""), contacts))
        elif key.partition(" ")[0] in family_records.RECORDS:
            family_records.record(party, k, value, data.get("hero", ""))
        elif key.partition(" ")[0] in hearsay.RECORDS:
            receipts.append(hearsay.record(party, k, value))
        elif key in neighborhood.RECORDS:
            neighborhood.record(party, value)
        elif key in harvest.RECORDS:
            harvest.record(party, value)
        elif key.partition(" ")[0] in pets.RECORDS:
            pets.record(party, k.strip(), value)
        elif key.partition(" ")[0] in hobbies.RECORDS:
            hobbies.record(party, k.strip(), value)
        elif key in household.RECORDS:
            household.record(party, value, data.get("hero", ""))
        elif key in housing.KEYWORDS:
            housing.configure(party, value)
        elif key.partition(" ")[0] in barter.KEYS:
            barter.record(s, k.strip(), value, goods)
        elif key.partition(" ")[0] in academy.RECORDS:
            require(education)
            academy.record(s, k.strip(), value, education)
        elif appraisals.handles(key, value):
            require(purchase_labels)
            receipt = appraisals.record(party, k.strip(), value, goods, purchase_labels)
            receipts.append(receipt)
            chronicle.add(party, receipt)
        elif key.partition(" ")[0] in school_records.RECORDS:
            school_records.record(s, k.strip(), value)
        elif key.partition(" ")[0] in career.RECORDS:
            career.record(s, k.strip(), value)
        elif key.partition(" ")[0] in employment.RECORDS:
            employment.record(s, k.strip(), value)
        elif key.partition(" ")[0] in payers.RECORDS:
            require(purchase_labels)
            receipt = payers.record(party, k.strip(), value, goods, purchase_labels)
            receipts.append(receipt)
            chronicle.add(party, receipt)
        elif key in market.RECORDS:
            market.configure(s, market.RECORDS[key], value)
        elif key in ("событие", "event", "予定", "日程"):
            agenda.change(party, "event", value)
        elif key in ("хроника", "chronicle", "编年史", "年代記"):
            prefix, sep, content = value.partition("|")
            if sep and prefix.strip().casefold() in ("тайно", "скрыто", "secret", "hidden", "非公開", "秘密", "隐藏"):
                require(content.strip())
                chronicle.add(party, content.strip(), visibility="тайно")
            else:
                chronicle.add(party, value)
        elif key in ("факт", "fact", "事实", "事実"):
            require(len(daily.migrate_notes(s)) < 60)
            s["note_id"] += 1
            s["notes"].append(
                {
                    "id": s["note_id"],
                    "turn": s["turn"],
                    "subject": "",
                    "note": value,
                    "status": "confirmed",
                }
            )
        elif key.startswith("надеть "):
            from .inventory import equip
            from .table import person

            equip(s, person(s, name(k.split(maxsplit=1)[1])), value)
        else:
            raise ValueError("unknown record")
    return "\n".join([label.format(count=len(lines)), *receipts])


def change(s, hero, action, data, *, cast, lines):
    value = public(checked(data.get("value", ""), 180))
    if action == "records":
        return records(
            s,
            data,
            lines["recovery"]["recorded"],
            lines["panel"]["goods"],
            education=lines["education"],
            games=lines["leisure"],
            guild=lines["membership"],
            contacts=lines["knowledge"],
            purchase_labels={**lines["scene_items"], "family": lines["finance"]["family_cash"]},
        )
    labels = lines["master"]
    if action == "people_mode":
        populate(s, value, cast)
        return labels["people"][value]
    if action == "people_drop":
        from . import promises

        involved = {r["кто"] for r in s["ledger"].get("долги", [])}
        involved.update(r[k] for r in s["ledger"].get(promises.KEY, []) for k in ("кто", "кому"))
        involved.update(s["ledger"].get(promises.SCORES, {}))
        involved.update(knowledge.cast(s["ledger"]))
        for hero in (s, *s.get("heroes", {}).values()):
            involved.update(hero.get("kinship", {}))
        involved.update(s.get("company", {}).get("names", []))
        for report in s.get("rumors", []):
            if not report.get("denied") and not report.get("stale") and not report.get("hushed"):
                involved.update(report["heard"])
                involved.update(report.get("about", [report["subject"]]))
        involved.update(
            row.get(key) for row in s.get("inbox", []) for key in ("от", "кому")
        )
        removed = [
            who
            for who, row in s["npcs"].items()
            if row.get("introduced")
            and not row.get("key")
            and not row.get("trust")
            and who not in involved
        ]
        for who in removed:
            for hero in (s, *s.get("heroes", {}).values()):
                hero.get("_seen_looks", {}).pop(who, None)
            s.get("_attitude_echo", {}).pop(who, None)
            del s["npcs"][who]
        return " · ".join(removed) or labels["nobody"]
    if action == "party_mode":
        s["party_mode"] = (
            "компания" if s.get("party_mode", "соло") == "соло" else "соло"
        )
        return labels["group" if s["party_mode"] == "компания" else "solo"]
    if action == "conduct_reset":
        s["style"] = s["conduct"] = ""
        s["directions"] = []
        return labels["reset"]
    if action == "conduct_preset":
        require(value in PRESETS)
        _, keys = PRESETS[value]
        s["style"], s["conduct"] = value, ""
        s["directions"] = list(keys)
        return labels["presets"][value]
    if action in ("conduct_toggle", "theme_find", "theme_toggle"):
        if action == "theme_find":
            matches = [
                k
                for k, v in THEMES.items()
                if value and any(value.casefold() in label.casefold() for label in (v, lines["topics"][k]))
            ]
            require(len(matches) == 1)
            value = matches[0]
        group, options = (
            ("directions", STYLES) if action == "conduct_toggle" else ("themes", THEMES)
        )
        require(value in options)
        if group == "directions":
            s["style"] = s["conduct"] = ""
        caption = (lines["topics"] if group == "themes" else labels["styles"])[value]
        chosen = s.setdefault(group, [])
        if value in chosen:
            chosen.remove(value)
            if group == "themes":
                topic.skip(s, value)
            return "− " + caption
        chosen.append(value)
        if group == "directions":
            s[group] = story_setup.normalize(chosen)
        return "+ " + caption
    if action == "stash_drop":
        hero.setdefault("stash", []).remove(value)
        return value
    if action == "tidy":
        s["places"] = list(dict.fromkeys([*s["places"], s["location"]]))
        for actor in (s, *s.get("heroes", {}).values()):
            actor["bag"] = {
                k: v for k, v in actor["bag"].items() if v or k in {"ration", "bandage"}
            }
        daily.migrate_notes(s)
        return labels["tidy"]
    raise ValueError("unknown control")


def fix(s, h, code):
    from . import illness

    if code == "heal":
        require(not h.get("dead"))
        h.update(
            hp=h["max_hp"], bleed=0, bleed_minutes=0, wounds=[], injuries=[], illness=0
        )
        h.setdefault("needs", {})["боль"] = 0
        illness.clear(Party(s), h["name"])
    elif code == "sober":
        effects = h.pop("intoxication", None)
        if effects and "substance" in effects:
            h["intoxication"] = {"substance": effects["substance"]}
    elif code == "mana":
        h["mana"] = h.get("mana_max", 0)
    elif code == "acqall":
        for npc in s["npcs"].values():
            npc["introduced"] = False
            npc["met"] = True
    elif code in ("nails", "unmakeup"):
        field = "nail_style" if code == "nails" else "cosmetics"
        h.pop(field, None)
        h.pop(field + "_locked", None)
        if field == "cosmetics":
            from .wear import reset_face

            h.pop("makeup", None)
            reset_face(h)
        else:
            from .wear import reset_polish

            reset_polish(h)
    elif code == "artheal":
        for row in h.get("marks", []):
            row["until"] = Party(s).day
    elif code == "unbind":
        for slot, item in list(h.get("gear", {}).items()):
            obj = s.get("things", {}).get(item, {})
            if obj.get("cursed") or obj.get("removable") is False:
                from .inventory import give

                del h["gear"][slot]
                give(s, h, item)
    elif code == "clothesfix":
        h["dirty"] = []
        h["damage_by_item"] = {}
    else:
        raise ValueError("unknown repair")
    return "Обновлено · " + h["name"]


def diagnostics(s):
    known = {*s["places"], s["location"], *s.get("map", {})}
    gaps = [n for n, npc in s["npcs"].items() if npc["location"] not in known]
    gaps.extend(
        n
        for n, place in s.get("map", {}).items()
        if any(x not in known for x in place.get("exits", []))
    )
    pending = [x["что"] for x in s["simulation"]["deadlines"]]
    return {
        "turns": s["turn"],
        "calls": s.get("narrations", 0),
        "gaps": gaps,
        "pending": pending,
    }
