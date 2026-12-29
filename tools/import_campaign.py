"""Preview or import one sanitised classic campaign from a closed SQLite copy."""

import argparse
import json
import re
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from ely.core.store import Store
from plugins.gm import (
    agenda,
    attitudes,
    bank,
    circles,
    contact_looks,
    daily,
    dates,
    deadlines,
    harvest,
    hero_habits,
    hobbies,
    household,
    housing,
    illness,
    initiative,
    inventory,
    kinship,
    knowledge,
    law,
    meetings,
    neighborhood,
    npc_activity,
    npc_cards,
    npc_dialogue,
    npc_mood,
    pets,
    presence,
    proficiencies,
    promises,
    roads,
    routines,
    rumors,
    social,
    surnames,
    visits,
    wardrobe,
)
from plugins.gm.actors import remember_names
from plugins.gm.campaigns import Party, checked, public, text, view
from plugins.gm.dice import roll
from plugins.gm.plugin import GameMaster
from plugins.gm.table import BACKSTORY_LIMIT, TRAITS, effect_key, name, require
from tools import (
    campaign_channels,
    campaign_finance,
    campaign_health,
    campaign_housing,
    campaign_jobs,
    campaign_school,
    campaign_story,
)

TABLES = {
    "parties": "title setting story tone clock here freeplay combat round_no turn_order whose_turn mode world",
    "heroes": "name role hp hp_max condition money mana mana_max fame status items worn traits needs skills scales look dirt jobs alarm",
    "skills": "name trait roots about adult",
    "events": "at what place who done",
    "stash": "place item",
    "shops": "name kind hours place",
    "goods": "shop item price",
    "vacancies": "name place when_text pay needs",
    "lore": "kind text pinned status",
    "npcs": "name who place faction attitude wants bond",
    "things": "name about slot effects cursed removable kind",
    "places": "name about ways been faction",
    "clocks": "name size filled",
    "enemies": "name hp hp_max defence damage",
}


def read_tables(
    db, key, *, with_family=False, with_facts=False, with_characters=False,
    with_habits=False, with_scene=False, with_hero_details=False, with_concept=False,
):
    allowed = {
        x[0] for x in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    result = {}
    for label, columns in TABLES.items():
        table = "gm_" + label
        if table not in allowed or (label == "lore" and not with_facts):
            result[label] = []
            continue
        known = {x[1] for x in db.execute(f"PRAGMA table_info({table})")}
        if with_concept and label == "parties":
            columns += " concept"
        if with_scene and label == "parties":
            columns += " scene"
        if label == "heroes" and with_hero_details:
            columns += " backstory aka pose"
        if label == "heroes" and with_habits:
            columns += " habits"
        if label == "npcs" and with_characters:
            columns += " card routine voice pose"
            if with_facts:
                columns += " notes"
        elif label == "npcs" and with_family:
            columns += " card"
        fields = [k for k in columns.split() if k in known]
        require(fields and "party_key" in known)
        clause = ""
        if label == "skills":
            require("adult" in known)
            clause = " AND adult=0"
        if label == "lore":
            require("kind" in known)
            clause = " AND kind='факт'"
        query = f"SELECT {','.join(fields)} FROM {table} WHERE party_key=?{clause} ORDER BY rowid LIMIT 1001"
        result[label] = [dict(r) for r in db.execute(query, (key,))]
        require(len(result[label]) <= 1000)
    require(len(result["parties"]) == 1 and result["heroes"])
    return result


def decoded(row, key, kind):
    value = json.loads(row[key]) if row.get(key) else kind()
    require(isinstance(value, kind))
    return value


def words(row, key, n=120):
    return public(checked(row.get(key, ""), n))


def story_field(row, key, limit):
    """Flatten line breaks from the classic multiline editor without truncating text."""
    raw = row.get(key, "")
    if raw is None:
        return ""
    require(isinstance(raw, str) and len(raw) <= 4000)
    if any(c in raw for c in "\r\n\t"):
        raw = re.sub(r"[ \r\n\t]+", " ", raw)
    return public(checked(raw, limit))


def integer(row, key, default, low=0, high=10**9):
    value = row.get(key, default)
    require(type(value) is int and low <= value <= high)
    return value


def traits(row, key):
    values = decoded(row, key, dict)
    return {
        ("дух" if k == "нрав" else k): integer(values, k, 0, -10, 10)
        for k in values
        if k in (*TRAITS, "нрав")
    }


def filter_levels(db, party, data):
    restricted = set()
    if db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='gm_skills'"
    ).fetchone():
        hidden = db.execute(
            "SELECT name FROM gm_skills WHERE party_key=? AND adult IS NOT 0 LIMIT 1001",
            (party,),
        ).fetchall()
        require(len(hidden) <= 1000)
        restricted = {proficiencies.key(r[0]) for r in hidden}
    known = {name(row["name"]): row for row in data["skills"]}
    skipped = 0
    for row in data["heroes"]:
        selected = {}
        values = decoded(row, "skills", dict)
        for raw in values:
            label, trait = proficiencies.lookup(known, raw)
            if (
                not trait
                or proficiencies.key(raw) in restricted
                or proficiencies.key(label) in restricted
            ):
                skipped += 1
                continue
            selected[label] = max(
                selected.get(label, 0), integer(values, raw, 0, 0, 100)
            )
        row["skills"] = text(selected)
    return skipped


def restore_pet(member, world, now):
    entries = world.get("питомец", {})
    require(isinstance(entries, dict))
    row = entries.get(member["name"], {})
    require(isinstance(row, dict))
    if "кто" not in row and "вид" not in row:
        return
    kind = name(row.get("вид"), 30).casefold()
    require(kind in pets.KINDS)
    pet = {
        "name": name(row.get("кто"), 30),
        "kind": kind,
        "temper": words(row, "нрав", 80),
        "hunger": integer(row, "голод", 20, high=100),
        "bond": integer(row, "привязанность", 60, high=100),
        "fed": integer(row, "кормили", now),
        "through": integer(row, "считали", now),
        "carry": integer(row, "дробь", 0, high=59),
        "hungry_minutes": integer(row, "голодные_минуты", 0, high=1439),
    }
    if "выходка" in row:
        pet["alert_day"] = integer(row, "выходка", 0, high=100000)
    member["pet"] = pet


def reviewed_habits(row, day):
    habits = decoded(row, "habits", list)
    require(len(habits) <= 40)
    seen = set()
    result = []
    for entry in habits:
        require(isinstance(entry, dict))
        when = entry["когда"]
        what = name(entry["что"], 240)
        on = entry.get("вкл", True)
        source = entry.get("источник", "manual")
        require(when in hero_habits.TIMES and type(on) is bool)
        require(source in ("base", "manual", "learned", "canon"))
        until = integer(entry, "до", 0)
        who = words(entry, "кто", 80)
        require(not who or when == "при встрече")
        key = (
            when,
            " ".join(what.casefold().replace("ё", "е").split()),
            who.casefold(),
        )
        if key in seen or (until and until < day):
            continue
        seen.add(key)
        habit = {
            "index": len(result),
            "when": when,
            "what": what,
            "on": on,
            "source": source,
        }
        if who:
            habit["who"] = who
        if until:
            habit["until"] = until
        result.append(habit)
    return result


def restore_catalogue(s, rows):
    skipped = 0
    for row in rows:
        item = name(row["name"])
        require(item not in s["things"])
        effects = {}
        values = decoded(row, "effects", dict)
        for key in values:
            stat = effect_key(key)
            if not stat:
                skipped += 1
                continue
            require(stat not in effects)
            limit = 10 if stat in TRAITS else 500
            effects[stat] = integer(values, key, 0, -limit, limit)
        inventory.define(
            s, item, slot=words(row, "slot", 40), about=words(row, "about", 500),
            kind=words(row, "kind", 60), effects=effects,
            cursed=bool(integer(row, "cursed", 0, 0, 1)),
            removable=bool(integer(row, "removable", 1, 0, 1)),
        )
    return skipped


def build_hero(s, row):
    hp_max = integer(row, "hp_max", 10, 1, 100000)
    mana_max = integer(row, "mana_max", 0)
    items = decoded(row, "items", list)
    worn = decoded(row, "worn", list)
    require(len(items) <= inventory.BACKPACK_CAP + inventory.WARDROBE_CAP)
    require(len(worn) <= inventory.WARDROBE_CAP)
    bag = Counter(inventory.resolve(s, name(v)) for v in items)
    for item in bag:
        inventory.register_garment(s, item)
    gear = {}
    for item in worn:
        key = inventory.resolve(s, name(item))
        inventory.register_garment(s, key)
        slot = s["things"].get(key, {}).get("slot")
        if not slot or slot in gear:
            require(not wardrobe.locked(s, key))
            bag[key] += 1
        else:
            gear[slot] = key
    for item in ("ration", "bandage"):
        bag.setdefault(item, 0)
    needs = decoded(row, "needs", dict)
    skills = decoded(row, "skills", dict)
    actor = {
        "name": name(row["name"], 40),
        "role": words(row, "role", 400),
        "hp": integer(row, "hp", hp_max, 0, hp_max),
        "max_hp": hp_max,
        "coins": integer(row, "money", 0),
        "mana_max": mana_max,
        "mana": integer(row, "mana", 0, 0, mana_max),
        "traits": traits(row, "traits"),
        "status": words(row, "status"),
        "fame": integer(row, "fame", 0, -100, 100),
        "bag": dict(bag),
        "gear": gear,
        "needs": {k: integer(needs, k, 0, 0, 100) for k in needs if k in daily.NEEDS},
        "levels": {name(k): integer(skills, k, 0, 0, 100) for k in skills},
    }
    if "backstory" in row:
        story = row["backstory"]
        require(isinstance(story, str) and len(story) <= BACKSTORY_LIMIT)
        actor["backstory"] = public(checked(" ".join(story.splitlines()), BACKSTORY_LIMIT))
    if "pose" in row:
        actor["pose"] = words(row, "pose", 160)
    if "aka" in row:
        previous = words(row, "aka", 4096)
        remember_names(actor, (name(v.strip(), 40) for v in previous.split(",") if v.strip()))
    if "habits" in row:
        actor["habits"] = reviewed_habits(row, s["hour"] // 24 + 1)
    condition = row.get("condition") or "в строю"
    require(condition in {"в строю", "нокаут", "мёртв", "мертв"})
    if condition != "в строю":
        actor["hp"] = 0
        actor["dead"] = condition in {"мёртв", "мертв"}
    actor["look"] = words(row, "look", 400)
    scales = decoded(row, "scales", dict)
    actor["scales"] = {name(k): integer(scales, k, 0, 0, 100) for k in scales}
    actor["dirty"] = [name(v) for v in decoded(row, "dirt", list)]
    actor["hunger"] = actor["needs"].get("голод", 0) // 20
    inventory.capacity(s, actor)
    return actor


def restore_extras(s, data, party, *, with_hiding_places=False, with_housing=False):
    if party.get("mode") in ("компания", "соло"):
        s["party_mode"] = party["mode"]
    for row in data["skills"]:
        key = name(row["name"])
        trait = words(row, "trait")
        if trait == "нрав":
            trait = "дух"
        require(trait in TRAITS and key not in s.get("skills", {}))
        s.setdefault("skills", {})[key] = {
            "trait": trait,
            "words": ", ".join(name(v) for v in decoded(row, "roots", list)),
            "about": words(row, "about", 500),
        }
    require(len(data["lore"]) <= 60)
    for n, row in enumerate(data["lore"], 1):
        pinned = bool(integer(row, "pinned", 0, 0, 1))
        status = words(row, "status") or "confirmed"
        require(status in {"confirmed", "preliminary", "disputed", "cancelled"})
        require(not pinned or status == "confirmed")
        s.setdefault("notes", []).append(
            {
                "id": n,
                "note": name(row["text"], 600),
                "subject": "",
                "status": status,
                "pinned": pinned,
            }
        )
        s["note_id"] = n
    for row in data["events"]:
        at = integer(row, "at", 0)
        if not integer(row, "done", 0, 0, 1) and at > s["hour"] * 60 + s["minute"]:
            agenda.add(
                s, at, words(row, "what"), words(row, "place"), words(row, "who")
            )
    raw = party.get("world")
    if not raw or not isinstance(raw, str) or not raw.lstrip().startswith("{"):
        campaign_finance.restore(s, {})
        return
    world = decoded(party, "world", dict)
    from plugins.gm import seasonal

    seasonal.restore(s, world)
    edges = world.get(roads.KEY, {})
    require(isinstance(edges, dict))
    for origin, site in s["map"].items():
        for dest in site["exits"]:
            key = roads.edge(origin, dest)
            if key in edges:
                s["ledger"].setdefault(roads.KEY, {})[key] = integer(
                    edges, key, 0, 1, 1440
                )
    if with_housing:
        party["_skipped_hiding_places"] = campaign_housing.restore(s, world, include_hidden=with_hiding_places)
    calendar = world.get(dates.KEY)
    if calendar and calendar.get("год"):
        kind = calendar.get("вид", dates.GREG)
        require(kind in (dates.GREG, dates.OWN))
        s["ledger"][dates.KEY] = {
            "год": integer(calendar, "год", 1, 1, 9999),
            "старт": integer(calendar, "старт", 1, 1, 366),
            "вид": kind,
            "эра": words(calendar, "эра", 60),
        }
    from plugins.gm.progression import learn

    for actor in (s, *s["heroes"].values()):
        for section in ("магия", "форма"):
            values = world.get(section, {})
            require(isinstance(values, dict))
            saved = values.get(actor["name"], {})
            require(isinstance(saved, dict))
            if section == "форма" and saved:
                actor["fitness"] = integer(saved, "сила", 0, 0, 100)
            if section == "магия" and saved:
                spells = saved.get("чары", {})
                require(isinstance(spells, dict) and len(spells) <= 100)
                for title, record in spells.items():
                    require(isinstance(record, dict))
                    learn(
                        actor,
                        title,
                        integer(record, "цена", 2, 1, 10),
                        words(record, "школа", 30),
                    )
    campaign_finance.restore(s, world)


def restore_market(s, data):
    for row in data["stash"]:
        place, item = name(row["place"], 300), name(row["item"])
        cache = s.setdefault("storage", {}).setdefault(place, {})
        cache[item] = cache.get(item, 0) + 1
    for row in data["shops"]:
        key = name(row["name"])
        shops = s.setdefault("stores", {})
        require(key not in shops)
        shops[key] = {
            "place": words(row, "place", 300) or s["location"],
            "hours": words(row, "hours"),
            "kind": words(row, "kind"),
            "prices": {},
        }
    for row in data["goods"]:
        shop = name(row["shop"])
        require(shop in s.get("stores", {}))
        item = name(row["item"])
        prices = s["stores"][shop]["prices"]
        require(item not in prices)
        prices[item] = integer(row, "price", 0)
    for row in data["vacancies"]:
        key = name(row["name"])
        posts = s.setdefault("openings", {})
        require(key not in posts)
        posts[key] = {
            "site": words(row, "place", 300) or s["location"],
            "hours": words(row, "when_text"),
            "pay": integer(row, "pay", 0),
            "needs": words(row, "needs", 300),
        }


def restore_activity(s, who, card):
    npc = s["npcs"][who]
    now = Party(s).total()
    doing = card.get("делает", card.get("занятие", ""))
    if isinstance(doing, dict):
        since = integer(doing, "в", 0, 0, now)
        value = name(doing.get("что"), 300)
        if now - since <= npc_activity.BUSY:
            npc.setdefault("details", {})["занятие"] = value
            npc["activity_at"] = since
    elif doing != "":
        npc_activity.set_task(s, who, doing)
    if "в отъезде" in card:
        trip = card["в отъезде"]
        require(isinstance(trip, dict))
        until = integer(trip, "до", -1)
        reason = name(trip.get("что") or "в отъезде", 160)
        if until > now:
            npc_activity.depart(s, who, reason, until)


def restore_character(s, who, row, with_facts):
    npc = s["npcs"][who]
    card = decoded(row, "card", dict)
    for field in (
        "полное_имя",
        "инвентарь",
        "возраст",
        "облик",
        "телосложение",
        "характер",
        "профессия",
        "статус",
        "манера_речи",
    ):
        if field in card:
            npc_cards.apply(npc, field, card[field], home=s["location"])
    restore_activity(s, who, card)
    for field in ("voice", "pose"):
        if row.get(field):
            npc_cards.apply(npc, field, row[field], home=s["location"])
    axes = card.get("оси", {})
    require(isinstance(axes, dict))
    for field in npc_cards.AXES:
        if field in axes:
            value = integer(axes, field, 0, -100 if field == "власть" else 0, 100)
            npc_cards.apply(npc, field, value, home=s["location"])
    if with_facts:
        pair = card.get("обращение", {})
        require(isinstance(pair, dict))
        for key, field in (("герой", "to_contact"), ("он", "to_hero")):
            if key in pair and pair[key] != "":
                npc.setdefault("address", {})[field] = meetings.form(name(pair[key], 60))
        former = card.get("прежде", [])
        if isinstance(former, str):
            former = [part.strip() for part in former.split(",") if part.strip()]
        require(isinstance(former, list))
        if former:
            npc["former_names"] = [name(alias, 80) for alias in former[-4:]]
        attitudes.restore(npc, card.get("было", []))
        if row.get("notes"):
            npc["notes"] = words(row, "notes", 300)
        facts = card.get("факты", [])
        require(isinstance(facts, list) and len(facts) <= 20)
        for fact in facts:
            npc_cards.apply(npc, "факт", name(fact, 300), home=s["location"])
    emotions = card.get("эмоции", [])
    require(isinstance(emotions, list) and len(emotions) <= npc_mood.MAX_LIVE)
    now = s["hour"] * 60 + s["minute"]
    for entry in emotions:
        require(isinstance(entry, dict))
        until = integer(entry, "до", -1, 0)
        if until > now:
            npc_mood.add(npc, now, words(entry, "что", 120), until - now, refresh=True)
    if with_facts:
        quotes = card.get("реплики", [])
        require(isinstance(quotes, list) and len(quotes) <= npc_dialogue.LIMIT)
        for entry in quotes:
            require(isinstance(entry, dict))
            until = integer(entry, "до", -1, 0)
            if until > now:
                npc_dialogue.remember(npc, now, words(entry, "что", 200), until)
    if plan := decoded(row, "routine", dict):
        raw = "; ".join(f"{name(k, 80)} — {name(v, 240)}" for k, v in plan.items())
        routines.assign(s, who, npc, public(checked(raw)))
        require(len(npc.get("plan", {})) == len(plan))
    if "план" in card:
        project = card["план"]
        require(isinstance(project, dict))
        steps = project.get("шаги", [])
        require(isinstance(steps, list) and len(steps) <= 8)
        now = s["hour"] * 60 + s["minute"]
        npc["project"] = {
            "goal": name(project["цель"], 160),
            "steps": [name(v, 120) for v in steps],
            "done": integer(project, "шаг", 0, 0, len(steps)),
            "pace": integer(project, "темп", 1440, 1),
            "since": integer(project, "с", now, 0, now),
        }


def restore_birthdays(state, world):
    saved = world.get("дни_рождения", {})
    require(isinstance(saved, dict))
    members = {state["name"]: state, **state["heroes"], **state["npcs"]}
    for who, member in members.items():
        if who in saved:
            value = checked(saved[who], 32).replace("/", ".").replace("-", ".")
            member["birthday"] = npc_cards.birthday(value)


def restore_law(state, world):
    records = world.get(law.KEY, {})
    heroes = {state["name"], *state["heroes"]}
    require(isinstance(records, dict) and records.keys() <= heroes)
    today = Party(state).day
    saved = {}
    for who, row in records.items():
        require(isinstance(row, dict))
        item = {
            "внимание": integer(row, "внимание", 0, 0, law.MAX),
            "день": integer(row, "день", today, 1, today),
        }
        if "розыск" in row:
            item["розыск"] = integer(row, "розыск", 0, 1, today)
        charges = row.get("дело", [])
        require(isinstance(charges, list) and len(charges) <= 6)
        if charges:
            titles = [name(v, 120) for v in charges]
            require(len(set(titles)) == len(titles))
            item["дело"] = titles
        if "судимость" in row:
            item["судимость"] = name(row["судимость"], 120)
        if "срок" in row:
            term = row["срок"]
            require(isinstance(term, dict) and term.get("вид") in ("probation", "service"))
            kind = term["вид"]
            end = integer(term, "до", 0, 1, today + 14)
            shifts = integer(term, "смен", 0, 0, 7 if kind == "service" else 0)
            if end >= today:
                item["срок"] = {"вид": kind, "до": end, "смен": shifts}
        if item["внимание"] or len(item) > 2:
            saved[who] = item
    if saved:
        state["ledger"][law.KEY] = saved


def restore_visits(state, world):
    records = world.get("визиты", [])
    require(isinstance(records, list) and len(records) <= visits.KEEP)
    party = Party(state)
    expired = 0
    for row in records:
        require(isinstance(row, dict))
        who = name(row.get("кто"))
        reason = words(row, "зачем", 80)
        require(row.get("статус") in ("идёт", "кончен") and "с" in row and "до" in row)
        start = integer(row, "с", 0, 0, party.total())
        end = integer(row, "до", 0, start + 15, start + visits.MAXIMUM)
        expired += visits.restore(party, who, reason, start, end, row["статус"] == "кончен")
    return expired


def restore_reactions(state, world):
    echoes = world.get("знакомец_эхо", {})
    require(isinstance(echoes, dict))
    if not echoes:
        return
    turn = integer(world, "ходов", 0)
    for who in state["npcs"]:
        if who not in echoes:
            continue
        row = echoes[who]
        require(isinstance(row, dict))
        if integer(row, "ход", 0) != turn:
            continue
        score, _, reason = words(row, "строка", 160).partition("|")
        if reason and score.removeprefix("+").isdecimal() and len(score) <= 4:
            state.setdefault("_attitude_echo", {})[who] = [
                int(score), " ".join(reason.casefold().split())[:60]
            ]


def restore_looks(state, world):
    memories = world.get("видели", {})
    require(isinstance(memories, dict))
    for who in state["npcs"]:
        by_hero = memories.get(who, {})
        require(isinstance(by_hero, dict))
        for hero in (state, *state["heroes"].values()):
            row = by_hero.get(hero["name"], {})
            require(isinstance(row, dict))
            look = {k: v for field, k in contact_looks.FIELDS.items() if (v := words(row, field))}
            if look:
                hero.setdefault("_seen_looks", {})[who] = look


def restore_meetings(state, world):
    rows = world.get("знакомство", {})
    require(isinstance(rows, dict))
    for who, npc in state["npcs"].items():
        if who not in rows:
            continue
        row = rows[who]
        require(isinstance(row, dict))
        require(all(type(row.get(k, False)) is bool for k in ("она", "он", "слышал")))
        meetings.save(npc, row.get("она", False), row.get("он", False),
                      row.get("слышал", False), words(row, "прозвище", 40))


def restore_company(state, world):
    presence.restore(state, world.get("присутствие", {}))
    seen = world.get("seen", {})
    require(isinstance(seen, dict))
    for who, mark in seen.items():
        if who in state["npcs"]:
            require(isinstance(mark, dict) and "at" in mark)
            state.setdefault("seen", {})[who] = {"place": name(mark.get("place"), 100), "at": integer(mark, "at", 0)}
    cast = world.get("company")
    if cast is None:
        return
    require(isinstance(cast, dict))
    place = words(cast, "place", 100)
    names = cast.get("names", [])
    require(isinstance(names, list) and len(names) <= 6)
    seats = []
    for raw in names:
        who = name(raw)
        if who not in state["npcs"] or who in seats or who in state.get("absent", {}):
            continue
        if place == state["location"]:
            seats.append(who)
            state["npcs"][who]["location"] = place
    state["company"] = {"place": state["location"], "names": seats}


def restore_neighbors(state, world):
    party = Party(state)
    data = world.get("соседи", {})
    require(isinstance(data, dict))
    flag = str(world.get("соседи_есть", "")).strip().casefold()
    if flag in neighborhood.YES | neighborhood.NO:
        neighborhood.record(party, flag)
    elif data.get("есть") is True or data.get("имена") or data.get("жильцы"):
        neighborhood.record(party, "yes")
    witnesses = data.get("свидетели", {})
    require(isinstance(witnesses, dict))
    if witnesses.get("день") == party.day:
        places = witnesses.get("места", [])
        require(isinstance(places, list) and len(places) <= 30)
        neighborhood.restore_witnesses(party, [name(p, 100) for p in places])
    if data.get("день") == party.day and data.get("место"):
        neighborhood.restore_noise(
            party, name(data["место"], 100), integer(data, "шум", 0, 0, 2),
            data.get("стук") == party.day,
        )


def restore_household(state, world):
    raw = world.get("дом", {})
    require(isinstance(raw, dict))
    if not raw.keys() & {"ритуалы", "тепло", "события", "заведён", "ритуал_напомнена", "за день", "день"}:
        return
    day = state["hour"] // 24 + 1
    require(type(raw.get("заведён", False)) is bool)
    data = state["household"] = {
        "warmth": integer(raw, "тепло", 40, 0, 100),
        "kept": raw.get("заведён", False),
        "events": integer(raw, "события", 0),
        "day": integer(raw, "день", 0, 0, day),
        "change": integer(raw, "за день", 0, -household.LIMIT, household.LIMIT),
    }
    items = raw.get("ритуалы", [])
    require(isinstance(items, list) and len(items) <= 12)
    for item in items:
        household.tradition(state, name(item, 100))
    if "ритуал_напомнена" in raw:
        mark = raw["ритуал_напомнена"]
        require(isinstance(mark, dict) and "минута" in mark)
        data["reminded"] = integer(mark, "минута", 0, 0, state["hour"] * 60 + state["minute"])


def restore_names(state, world, *, family):
    actors = {h["name"]: h for h in (state, *state.get("heroes", {}).values())}
    source = world.get("фамилии" if family else "документы", {})
    if not family:
        actors.update(state["npcs"])
    require(isinstance(source, dict) and source.keys() <= actors.keys())
    for who, data in source.items():
        require(isinstance(data, dict))
        if family:
            choice = data.get("решено", False)
            require(type(choice) is bool)
            result = {"decided": choice}
            if "прежняя" in data:
                result["previous"] = words(data, "прежняя", 40)
            actors[who]["family_name"] = result
        else:
            forged = data.get("поддельные", False)
            printed = words(data, "имя")
            require(type(forged) is bool and any(c.isalpha() for c in printed))
            kind = words(data, "вид", 40) or surnames.kind(state) or "passport"
            actors[who]["papers"] = {"kind": kind, "name": printed, "forged": forged}


def restore_family(state, world):
    restore_household(state, world)
    links = world.get("родство", {})
    actors = {h["name"]: h for h in (state, *state.get("heroes", {}).values())}
    require(isinstance(links, dict) and links.keys() <= actors.keys())
    day = state["hour"] // 24 + 1
    cast = state["npcs"]
    for actor, people in links.items():
        require(isinstance(people, dict) and people.keys() <= cast.keys())
        for who, raw in people.items():
            require(isinstance(raw, dict))
            role = words(raw, "степень", 60)
            basis = words(raw, "основание", 60)
            blood = raw.get("кровное")
            if "кровное" in raw:
                require(type(blood) is bool)
                if not basis and not blood and kinship.lookup(kinship.ROLES, role.removeprefix("как ")) in kinship.BLOOD:
                    basis = "legal"
            row = kinship.link(state, actors[actor], who, role, basis, mutual=raw.get("обоюдознающие", True))
            require(blood is None or blood == (row["basis"] == "blood"))
            values = raw.get("динамика", {})
            require(isinstance(values, dict))
            row.update(warmth=integer(values, "тепло", 40, 0, 100), tension=integer(values, "напр", 0, 0, 100))
            stamp = values.get("штамп", [])
            require(isinstance(stamp, list) and len(stamp) in (0, 4))
            if stamp:
                require(all(type(n) is int for n in stamp))
                require(0 <= stamp[0] <= day and stamp[1] >= 0 and all(abs(n) <= kinship.DAY_LIMIT for n in stamp[2:]))
                if stamp[0] == day:
                    row.update(day=day, change={"warmth": stamp[2], "tension": stamp[3]})
    marriages = world.get("любовь", {})
    require(isinstance(marriages, dict))
    for actor, partners in marriages.items():
        require(isinstance(partners, dict))
        for who, details in partners.items():
            require(isinstance(details, dict))
            if details.get("статус") == "брак":
                require(actor in actors and who in cast)
                kinship.relationship(state, actors[actor], who, "брак")
    marks = world.get("семья_помощь", {})
    require(isinstance(marks, dict) and marks.keys() <= cast.keys())
    if marks:
        state["family_aid"] = {who: integer(marks, who, 0, 0, day) for who in marks}
    if "семья_событие" in world:
        event = world["семья_событие"]
        require(isinstance(event, dict))
        state["family_day"] = integer(event, "день", 0, 0, day)


def restore_rumors(state, world):
    restore_neighbors(state, world)
    reports = world.get("слухи", [])
    require(isinstance(reports, list) and len(reports) <= rumors.KEEP)
    journal = world.get(circles.KEY, [])
    scores = world.get(circles.SCORES, {})
    require(isinstance(journal, list) and len(journal) <= circles.KEEP)
    require(isinstance(scores, dict) and len(scores) <= 500)
    require(all(isinstance(r, dict) for r in reports))
    ledger = state["ledger"]
    for key in scores:
        place = name(key, 100)
        if place.lower() in circles.CODES:
            place = place.lower()
        dest = ledger.setdefault(circles.SCORES, {})
        require(place not in dest)
        dest[place] = max(-100, min(100, integer(scores, key, 0, -10**9, 10**9)))
    legacy = [r for r in reports if isinstance(r.get("круг"), str) and r["круг"].lower() in circles.CODES]
    seen = set()
    for row in [*journal, *legacy]:
        require(isinstance(row, dict))
        circle = name(row.get("круг")).lower()
        require(circle in circles.CODES)
        claim = " ".join(name(row.get("что"), 200).split())
        day = integer(row, "день", 0)
        identity = circle, claim.casefold()
        if identity not in seen:
            seen.add(identity)
            notes = ledger.setdefault(circles.KEY, [])
            notes.append({"круг": circle, "что": claim, "день": day})
            del notes[:-circles.KEEP]
    for index, item in enumerate((r for r in reports if r not in legacy), 1):
        for flag in ("в народе", "молчит", "старо", "пущено", "опровергнуто"):
            require(type(item.get(flag, False)) is bool)
        heard = item.get("знают", [])
        about = item.get("о ком", [])
        hands = item.get("руки", {})
        require(isinstance(heard, list) and len(heard) <= len(state["npcs"]))
        require(all(isinstance(n, str) and n in state["npcs"] for n in heard))
        require(len(set(heard)) == len(heard))
        require(isinstance(about, list) and len(about) <= 100)
        about = [name(n) for n in about]
        require(isinstance(hands, dict) and hands.keys() <= set(heard))
        day = integer(item, "день", 0)
        state.setdefault("rumors", []).append({
            "id": index, "text": name(item.get("что"), 300), "kind": words(item, "вид", 80),
            "day": day, "public": item.get("в народе", False) and not item.get("молчит", False),
            "denied": item.get("опровергнуто", False), "hushed": item.get("молчит", False),
            "seeded": item.get("пущено", False),
            "circle": words(item, "круг", 80), "heard": heard,
            "subject": about[0] if about else "", "about": about,
            "hands": {who: integer(hands, who, 1, 0, 1000) for who in heard},
            "stale": item.get("старо", False) or state["hour"] // 24 + 1 > day + rumors.FRESH_DAYS,
            "reactions": {},
        })
        state["rumor_id"] = index


def restore_knowledge(state, world):
    names = knowledge.roster(state["npcs"])
    ledger = state["ledger"]
    heroes = {state["name"], *state["heroes"]}

    def resolve(raw):
        who = names.get(knowledge.roster_key(name(raw)))
        require(who)
        return who

    facts = world.get(knowledge.FACTS, {})
    ties = world.get(knowledge.TIES, {})
    require(isinstance(facts, dict) and len(facts) <= len(state["npcs"]))
    require(isinstance(ties, dict) and ties.keys() <= heroes)
    for raw, rows in facts.items():
        who = resolve(raw)
        require(isinstance(rows, list) and len(rows) <= 8)
        require(who not in ledger.get(knowledge.FACTS, {}))
        for row in rows:
            require(isinstance(row, dict))
            ledger.setdefault(knowledge.FACTS, {}).setdefault(who, []).append({
                "факт": name(row.get("факт"), 120), "источник": name(row.get("источник", "вживую"), 40),
                "день": integer(row, "день", 0), "уверенность": integer(row, "уверенность", 2, 1, 3),
            })
    for actor, graph in ties.items():
        require(isinstance(graph, dict) and len(graph) <= len(state["npcs"]))
        for raw, rows in graph.items():
            who = resolve(raw)
            require(isinstance(rows, list) and len(rows) <= len(state["npcs"]))
            for row in rows:
                require(isinstance(row, dict))
                other = resolve(row.get("с кем"))
                role = name(row.get("кем"))
                require(other != who and role in knowledge.TYPES)
                dest = ledger.setdefault(knowledge.TIES, {}).setdefault(actor, {}).setdefault(who, [])
                require(all(edge["с кем"] != other for edge in dest))
                default = knowledge.ROLES[knowledge.TYPES[role]][1]
                dest.append({"с кем": other, "кем": role, "тепло": integer(row, "тепло", default, -3, 3),
                             "день": integer(row, "день", 1)})
    stamp = world.get(knowledge.NOTIFIED, {})
    if type(stamp) is int:
        stamp = dict.fromkeys(ties, stamp)
    require(isinstance(stamp, dict))
    for actor in ties:
        if actor in stamp:
            ledger.setdefault(knowledge.NOTIFIED, {})[actor] = integer(stamp, actor, 0)


def restore_promises(state, world):
    ledger = state["ledger"]
    heroes = {state["name"], *state["heroes"]}
    rows = world.get(promises.KEY, [])
    scores = world.get(promises.SCORES, {})
    favors = world.get(social.KEY, [])
    require(isinstance(rows, list) and len(rows) <= 20)
    require(isinstance(scores, dict) and len(scores) <= 500)
    require(isinstance(favors, list) and len(favors) <= 20)
    for i, row in enumerate(rows, 1):
        require(isinstance(row, dict) and row["статус"] in (promises.LIVE, promises.KEPT, promises.BROKEN))
        who = name(row["кто"])
        require(who not in heroes or who not in state["npcs"])
        ledger.setdefault(promises.KEY, []).append({
            "id": i, "кто": who, "что": name(row["что"], 100), "кому": words(row, "кому", 80),
            "до": integer(row, "до", 0), "статус": row["статус"],
        })
    for who in scores:
        require(who == name(who))
        ledger.setdefault(promises.SCORES, {})[who] = integer(scores, who, 50, 0, 100)
    for row in favors:
        require(isinstance(row, dict))
        who = name(row["кто"], 60)
        require(row["кому"] in ("героиня", who))
        debt = {"кто": who, "что": name(row["что"]), "кому": row["кому"], "день": integer(row, "день", 0)}
        if "герой" in row:
            require(row["герой"] in heroes)
            debt["герой"] = row["герой"]
        for key in ("до", "напомнили"):
            if key in row:
                debt[key] = integer(row, key, 0)
        ledger.setdefault(social.KEY, []).append(debt)


def restore_deadlines(state, world):
    timers = world.get(deadlines.KEY, [])
    require(isinstance(timers, list) and len(timers) <= 15)
    now = state["hour"] * 60 + state["minute"]
    active = []
    visible = 0
    for row in timers:
        require(isinstance(row, dict))
        due = integer(row, "до", 0, 1)
        if due <= now:
            continue
        hidden = row.get("скрытый", False)
        require(type(hidden) is bool)
        item = {
            "что": name(row["что"]),
            "до": due,
            "скрытый": hidden,
            "день_создан": integer(row, "день_создан", now // 1440, 0, now // 1440),
        }
        if not hidden:
            visible += 1
            item["id"] = visible
        active.append(item)
    if active:
        state["ledger"][deadlines.KEY] = active
    return len(timers) - len(active)


def resume_combat(state, party):
    """Resolve old seats only when the reviewed name history identifies one fighter."""
    names = {}
    for hero in (state, *state["heroes"].values()):
        for entry in (hero["name"], *hero.get("former_names", ())):
            names.setdefault(entry.casefold(), set()).add(hero["name"])
    for foe in state["enemies"]:
        names.setdefault(foe.casefold(), set()).add(foe)

    def resolve(entry):
        candidates = names.get(name(entry).casefold())
        require(candidates and len(candidates) == 1)
        return next(iter(candidates))

    seats = decoded(party, "turn_order", list)
    current = party.get("whose_turn", "")
    require(isinstance(current, str))
    order = [resolve(entry) for entry in seats]
    initiative.start(
        state, order, resolve(current) if current else "",
        integer(party, "round_no", 1, 1), include_foes=True, resuming=True,
    )
    return sum(a != b for a, b in zip(seats, order, strict=True))


def convert(data, key, *, with_characters=False, with_facts=False, with_hiding_places=False, with_housing=False, with_health=False,
            with_deadlines=False, with_promises=False, with_knowledge=False, with_family=False, with_documents=False, with_rumors=False, with_visits=False, with_law=False,
            with_channels=False, with_story=False, source_key=None):
    party = data["parties"][0]
    gm = GameMaster()
    store = Store(Path(":memory:"))
    try:
        gm.setup(SimpleNamespace(store=store))
        initial = json.loads(
            gm.create_world(
                key,
                world=words(party, "setting", 800) or words(party, "here", 300),
                use_example=False,
                premise=words(party, "story", 1600),
                title=words(party, "title"),
                tone=words(party, "tone"),
                hero=name(data["heroes"][0]["name"], 40),
                freeplay=bool(integer(party, "freeplay", 1, 0, 1)),
            )
        )
        require("error" not in initial)
        s = gm._read(key)
        # The constructor may seed an exchange from the premise of a new story.
        # A restored market must reflect only the recorded inventory and terms.
        s.pop("trades", None)
        s.pop("economy", None)
    finally:
        store.db.close()
    clock = decoded(party, "clock", dict)
    minute = integer(clock, "minute", 360, 0, 1439)
    if "minute" not in clock and "part" in clock:
        minute = (8, 13, 19, 23)[integer(clock, "part", 1, 0, 3)] * 60
    s["hour"] = (integer(clock, "day", 1, 1, 100000) - 1) * 24 + minute // 60
    s["minute"] = minute % 60
    s["location"] = words(party, "here", 300) or s["world"]
    s.update(things={}, heroes={}, map={}, clocks={}, enemies={})
    party["_skipped_item_effects"] = restore_catalogue(s, data["things"])
    for i, row in enumerate(data["heroes"]):
        hero = build_hero(s, row)
        if i == 0:
            s.update(hero)
        else:
            require(hero["name"] != s["name"] and hero["name"] not in s["heroes"])
            s["heroes"][hero["name"]] = hero
    restore_market(s, data)
    for row in data["places"]:
        s["map"][name(row["name"])] = {
            "about": words(row, "about", 500),
            "exits": [name(v) for v in decoded(row, "ways", list)],
            "visited": bool(integer(row, "been", 0, 0, 1))
            or name(row["name"]) == s["location"],
            "faction": words(row, "faction"),
        }
    restore_extras(s, data, party, with_hiding_places=with_hiding_places, with_housing=with_housing)
    raw = party.get("world")
    world = decoded(party, "world", dict) if with_story or (isinstance(raw, str) and raw.lstrip().startswith("{")) else {}
    if "scene" in party:
        scene = party["scene"]
        require(isinstance(scene, str) and len(scene) <= 4096)
        if scene.strip():
            s["last"] = public(checked(" ".join(scene.splitlines()), 4096))
    if with_story:
        party["_skipped_events"], party["_skipped_ranks"] = campaign_story.restore(s, world, source_key or key)
    if with_deadlines:
        party["_expired_deadlines"] = restore_deadlines(s, world)
    if "week_start" in clock:
        s["work_week_start"] = integer(clock, "week_start", 0, 0, 6)
    party["_skipped_produce"] = harvest.restore(Party(s), world)
    party["_skipped_careers"] = 0
    for row, member in zip(data["heroes"], (s, *s["heroes"].values()), strict=True):
        hobbies.restore(member, world)
        restore_pet(member, world, Party(s).total())
        campaign_school.restore(s, member, world)
        campaign_jobs.restore_alarm(s, member, row.get("alarm"), world)
        party["_skipped_careers"] += campaign_jobs.restore(s, member, decoded(row, "jobs", list), world)
    s["places"] = [
        s["location"],
        *(
            key
            for key, site in s["map"].items()
            if site.get("visited") and key != s["location"]
        ),
    ]
    for row in data["npcs"]:
        who = name(row["name"])
        require(who not in s["npcs"])
        s["npcs"][who] = {
            "role": words(row, "who"),
            "motive": words(row, "wants", 500),
            "location": words(row, "place") or s["location"],
            "faction": words(row, "faction"),
            "trust": integer(row, "attitude", 0, -100, 100) / 10,
            "bond": words(row, "bond"),
        }
        if with_family and not with_characters:
            row = {k: v for k, v in row.items() if k != "card"}
        restore_character(s, who, row, with_facts)
    if with_characters:
        campaign_finance.restore_wallets(s, world)
        restore_meetings(s, world)
        if with_facts:
            restore_looks(s, world)
            restore_reactions(s, world)
        marks = world.get("инициатива", {})
        require(isinstance(marks, dict))
        if marks:
            turn = integer(world, "ходов", 0)
            for who, mark in marks.items():
                if who in s["npcs"] and type(mark) is int and 0 <= mark <= turn:
                    left = npc_dialogue.REST - (turn - mark)
                    if left > 0:
                        s["npcs"][who]["initiative_left"] = left
    restore_birthdays(s, world)
    if with_knowledge or with_rumors:
        restore_company(s, world)
    if with_channels:
        party["_skipped_live"], party["_skipped_rivals"] = campaign_channels.restore(s, world)
    if with_law:
        restore_law(s, world)
    if with_visits:
        party["_expired_visits"] = restore_visits(s, world)
    if with_family:
        restore_family(s, world)
        for row in data["npcs"]:
            who = name(row["name"])
            last = words(decoded(row, "card", dict), "фамилия", 40)
            if last and " " not in who and surnames.full(s, who) == who:
                surnames.contact(s, who, last)
        restore_names(s, world, family=True)
    if with_documents:
        restore_names(s, world, family=False)
    if with_rumors:
        restore_rumors(s, world)
        warm = kinship.supporters(s)
        for report in s.get("rumors", []):
            if s["hour"] // 24 + 1 - report["day"] >= rumors.FRESH_DAYS and any(
                rumors.mentions(report, hero) for hero in warm
            ):
                report["stale"] = True
                report["reactions"] = {}
    if with_knowledge:
        restore_knowledge(s, world)
    if with_promises:
        restore_promises(s, world)
    for row in data["clocks"]:
        size = integer(row, "size", 6, 1, 100)
        filled = integer(row, "filled", 0, 0, size)
        s["clocks"][name(row["name"])] = {
            "progress": filled,
            "size": size,
            "complete": filled == size,
        }
    for row in data["enemies"]:
        foe = name(row["name"])
        require(foe not in (s["name"], *s["heroes"], *s["enemies"]))
        damage = words(row, "damage", 24) or "d6"
        roll(damage)
        maximum = integer(row, "hp_max", 6, 1, 500)
        s["enemies"][foe] = {
            "name": foe,
            "hp": integer(row, "hp", maximum, 0, maximum),
            "max_hp": maximum,
            "defence": integer(row, "defence", 11, 1, 50),
            "damage": damage,
        }
    if with_health:
        campaign_health.restore(s, world)
    if integer(party, "combat", 0, 0, 1):
        party["_relinked_fighters"] = resume_combat(s, party)
    require(len(public(text(s))) <= 500000)
    view(s)
    return s


def transfer(
    source,
    target,
    party,
    campaign,
    *,
    apply=False,
    with_facts=False,
    with_characters=False,
    with_habits=False,
    with_housing=False,
    with_hiding_places=False,
    with_health=False,
    with_deadlines=False,
    with_promises=False,
    with_knowledge=False,
    with_family=False,
    with_documents=False,
    with_rumors=False,
    with_visits=False,
    with_law=False,
    with_channels=False,
    with_story=False,
    with_scene=False,
    with_concept=False,
    with_hero_details=False,
):
    source = Path(source).resolve(strict=True)
    target = Path(target)
    require(source.is_file() and not target.is_symlink() and source != target.resolve())
    require(
        not target.exists()
        or (
            target.is_file()
            and target.stat().st_nlink == 1
            and not source.samefile(target)
        )
    )
    require(not any(Path(str(source) + ext).exists() for ext in ("-wal", "-journal")))
    require(
        type(with_facts) is bool
        and type(with_characters) is bool
        and type(with_habits) is bool
        and type(with_housing) is bool
        and type(with_hiding_places) is bool
        and (not with_hiding_places or with_housing)
        and type(with_health) is bool
        and type(with_deadlines) is bool
        and type(with_story) is bool
        and type(with_channels) is bool
        and type(with_law) is bool
        and type(with_visits) is bool
        and type(with_rumors) is bool
        and type(with_knowledge) is bool
        and type(with_family) is bool
        and type(with_documents) is bool
        and type(with_promises) is bool
        and type(with_scene) is bool
        and type(with_concept) is bool
        and type(with_hero_details) is bool
        and type(apply) is bool
        and campaign == name(campaign, 64)
    )
    with closing(
        sqlite3.connect(source.as_uri() + "?mode=ro&immutable=1", uri=True)
    ) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 2_000_000)
        data = read_tables(
            db,
            party,
            with_facts=with_facts,
            with_characters=with_characters,
            with_family=with_family,
            with_habits=with_habits,
            with_scene=with_scene,
            with_concept=with_concept,
            with_hero_details=with_hero_details,
        )
        try:
            skipped = filter_levels(db, party, data)
        except (KeyError, AttributeError, TypeError, IndexError) as exc:
            raise ValueError("invalid skill data") from exc
    selected = data["parties"][0]
    selected["setting"] = story_field(selected, "setting", 800)
    selected["story"] = story_field(selected, "story", 1600)
    used_concept = False
    if with_concept and not selected["story"]:
        selected["story"] = story_field(selected, "concept", 1600)
        used_concept = bool(selected["story"])
    try:
        s = convert(
            data, campaign, with_characters=with_characters, with_facts=with_facts, with_hiding_places=with_hiding_places, with_housing=with_housing,
            with_health=with_health, with_deadlines=with_deadlines, with_promises=with_promises,
            with_family=with_family, with_documents=with_documents, with_knowledge=with_knowledge, with_rumors=with_rumors, with_visits=with_visits, with_law=with_law,
            with_channels=with_channels, with_story=with_story, source_key=party,
        )
    except (KeyError, AttributeError, TypeError, IndexError) as exc:
        raise ValueError("unknown save structure") from exc
    restored = sum(len(h.get("habits", [])) for h in (s, *s["heroes"].values()))
    candidates = sum(len(decoded(h, "habits", list)) for h in data["heroes"])
    if apply:
        require(target.parent.is_dir())
        with closing(sqlite3.connect(target)) as db, db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("BEGIN IMMEDIATE")
            require(
                not db.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='gm_parties'"
                ).fetchone()
            )
            db.execute("""CREATE TABLE IF NOT EXISTS gm_campaign(
              scope TEXT, campaign TEXT, revision INTEGER NOT NULL, world TEXT NOT NULL,
              PRIMARY KEY(scope,campaign))""")
            cursor = db.execute(
                "INSERT OR IGNORE INTO gm_campaign VALUES('default',?,0,?)",
                (campaign, text(s)),
            )
            require(cursor.rowcount == 1)
    members = (s, *s["heroes"].values())
    worn = sum(len(h["gear"]) for h in members)
    jobs = [j for h in members if h.get("job") for j in (h["job"], *h.get("other_jobs", []))]
    return {
        **{key: len(v) for key, v in data.items()},
        **campaign_story.counts(s),
        "used_concept": used_concept,
        "skipped_faction_events": data["parties"][0].get("_skipped_events", 0),
        "skipped_memberships": data["parties"][0].get("_skipped_ranks", 0),
        "item_effects": sum(len(row["effects"]) for row in s["things"].values()),
        "skipped_item_effects": data["parties"][0]["_skipped_item_effects"],
        "worn_items": worn,
        "unequipped_items": sum(len(decoded(h, "worn", list)) for h in data["heroes"]) - worn,
        "skipped_careers": data["parties"][0].get("_skipped_careers", 0),
        "harvest": len(s["ledger"].get("harvest", {})),
        "skipped_produce": data["parties"][0].get("_skipped_produce", 0),
        "pets": sum(bool(h.get("pet")) for h in members),
        "hobbies": sum(bool(h.get("hobby")) for h in members),
        "students": sum(bool(h.get("education")) for h in members),
        "assignments": sum(len(h.get("education", {}).get("homework", [])) for h in members),
        "exams": sum(len(h.get("education", {}).get("exams", [])) for h in members),
        "careers": sum(bool(h.get("career")) for h in members),
        "credentials": sum(len(h.get("qualifications", [])) for h in members),
        "contracts": sum(not j["gig"] for j in jobs),
        "gigs": sum(j["gig"] for j in jobs),
        "incomes": sum(len(h.get("incomes", [])) for h in members),
        "applied": apply,
        "relinked_fighters": data["parties"][0].get("_relinked_fighters", 0),
        "combat_closed": bool(data["parties"][0].get("combat") and not s.get("initiative")),
        "backstories": sum(bool(h.get("backstory")) for h in members),
        "poses": sum(bool(h.get("pose")) for h in members),
        "former_names": sum(len(h.get("former_names", ())) for h in members),
        "scene": bool(data["parties"][0].get("scene", "").strip()),
        "currency": s.get("economy", {}).get("unit") or s.get("economy", {}).get("mode", ""),
        "shared_debt": bool(s.get("shared_debt")),
        "family_cashbox": "family_cash" in s,
        "provisional_currency": bool(s.get("economy", {}).get("provisional")),
        "active_illnesses": len(s["ledger"].get(illness.KEY, {})),
        "active_effects": sum(len(h.get("intoxication") or {}) for h in members),
        "active_injuries": sum(len(h.get("injuries", ())) for h in members),
        "hospital_stays": sum(bool(h.get("ward")) for h in members),
        "intensive_care": sum(bool(h.get("ward", {}).get("intensive")) for h in members),
        "homes": sum("home" in h for h in members),
        "linked_rooms": sum(len(h.get("home", {}).get("floor", {})) for h in members),
        "rental_bills": sum(bool(housing.payment(h.get("home", {}))) for h in (s, *s["heroes"].values())),
        "hiding_places": sum(map(len, s.get("_hiding", {}).values())),
        "skipped_hiding_places": data["parties"][0].get("_skipped_hiding_places", 0),
        "hero_habits": restored,
        "skipped_habits": candidates - restored,
        "skipped_skill_levels": skipped,
        "projects": sum("project" in npc for npc in s["npcs"].values()),
        "routines": sum("plan" in npc for npc in s["npcs"].values()),
        "traditions": len(s.get("household", {}).get("rituals", [])),
        "surname_choices": sum("family_name" in h for h in members),
        "documents": sum("papers" in h for h in (*members, *s["npcs"].values())),
        "family_links": sum(len(h.get("kinship", {})) for h in members),
        "rumors": len(s.get("rumors", [])),
        "open_cases": sum(bool(row.get("дело")) for row in s["ledger"].get(law.KEY, {}).values()),
        "wanted_heroes": sum(bool(row.get("розыск")) for row in s["ledger"].get(law.KEY, {}).values()),
        "sentences": sum(bool(row.get("срок")) for row in s["ledger"].get(law.KEY, {}).values()),
        "active_visits": len(visits.snapshot(Party(s))),
        "channels": sum(bool(h.get("channel")) for h in members),
        "fan_clubs": sum(bool(h.get("channel", {}).get("fans")) for h in members),
        "news_cycles": sum(bool(h.get("channel", {}).get("scandals")) for h in members),
        "rivals": sum("rival" in h.get("channel", {}) for h in members),
        "skipped_rivals": data["parties"][0].get("_skipped_rivals", 0),
        "skipped_live": data["parties"][0].get("_skipped_live", 0),
        "expired_visits": data["parties"][0].get("_expired_visits", 0),
        "seen_npcs": len(s.get("seen", {})),
        "absent_npcs": len(s.get("absent", {})),
        "company_members": len(s.get("company", {}).get("names", [])),
        "circle_reports": len(s["ledger"].get(circles.KEY, [])),
        "reputations": len(s["ledger"].get(circles.SCORES, {})),
        "npc_knowledge": sum(map(len, s["ledger"].get(knowledge.FACTS, {}).values())),
        "social_links": sum(len(rows) for graph in s["ledger"].get(knowledge.TIES, {}).values()
                            for rows in graph.values()),
        "character_facts": sum(len(npc.get("facts", [])) for npc in s["npcs"].values()),
        "scheduled": len(s.get("appointments", [])),
        "pledges": len(s["ledger"].get(promises.KEY, [])),
        "word_scores": len(s["ledger"].get(promises.SCORES, {})),
        "favors": len(s["ledger"].get(social.KEY, [])),
        "deadlines": len(s["ledger"].get(deadlines.KEY, [])),
        "hidden_deadlines": sum(t["скрытый"] for t in s["ledger"].get(deadlines.KEY, [])),
        "expired_deadlines": data["parties"][0].get("_expired_deadlines", 0),
        "birthdays": sum("birthday" in h for h in (*members, *s["npcs"].values())),
        "imported_facts": len(s.get("notes", [])),
        "accounts": len(s["ledger"].get(bank.KEY, {})),
        "roads": len(s["ledger"].get(roads.KEY, {})),
        "calendar": dates.KEY in s["ledger"],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--party", required=True)
    parser.add_argument("--campaign", required=True)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument(
        "--with-facts",
        action="store_true",
        help="Include reviewed campaign facts from the selected party",
    )
    parser.add_argument(
        "--with-characters",
        action="store_true",
        help="Include reviewed character fields, wallets, spending totals, routines, emotions, recent initiative and plans. Add --with-facts for character facts and recent dialogue.",
    )
    parser.add_argument(
        "--with-habits",
        action="store_true",
        help="Include reviewed hero routines, triggers and expiry dates without the original evidence.",
    )
    parser.add_argument(
        "--with-housing",
        action="store_true",
        help="Include reviewed hero homes, walkable floor plans and rent schedules. Skip hidden notes by default.",
    )
    parser.add_argument(
        "--with-hiding-places",
        action="store_true",
        help="With --with-housing, include reviewed hiding-place descriptions and the last search per hero.",
    )
    parser.add_argument(
        "--with-health",
        action="store_true",
        help="Include reviewed active injuries, timed effects, ordinary illnesses and inpatient stays. Omit notes and history.",
    )
    parser.add_argument(
        "--with-deadlines",
        action="store_true",
        help="Include reviewed pending game timers, including hidden events. Skip expired timers.",
    )
    parser.add_argument(
        "--with-channels",
        action="store_true",
        help="Import in-game followers, fan club and news counters, session counts, earnings totals and equipment. Skip text and live sessions.",
    )
    parser.add_argument(
        "--with-law",
        action="store_true",
        help="Include reviewed charges, convictions, wanted status and active sentences for party heroes.",
    )
    parser.add_argument(
        "--with-visits",
        action="store_true",
        help="Include reviewed temporary visits, their purposes and the remaining time.",
    )
    parser.add_argument(
        "--with-rumors",
        action="store_true",
        help="Include reviewed reports, witnesses, retellings, circles, reputation, participants, absences and sightings. Add --with-knowledge for social ties.",
    )
    parser.add_argument(
        "--with-documents",
        action="store_true",
        help="Include reviewed in-game identity documents, including aliases. Off by default.",
    )
    parser.add_argument(
        "--with-family",
        action="store_true",
        help="Include reviewed family roles, surname choices, warmth, tension, household traditions and cooldowns. Excludes private notes.",
    )
    parser.add_argument(
        "--with-knowledge",
        action="store_true",
        help="Include reviewed witness reports, sources, confidence, social ties, scene participants, absences and sightings.",
    )
    parser.add_argument(
        "--with-promises",
        action="store_true",
        help="Include reviewed promises, speaker credibility and reciprocal favours. Review personal text first.",
    )
    parser.add_argument(
        "--with-story",
        action="store_true",
        help="Import reviewed quest text, stages, conflict, factions, ranks and pending faction events.",
    )
    parser.add_argument(
        "--with-concept",
        action="store_true",
        help="Use the reviewed classic concept as a fallback when the story field is empty.",
    )
    parser.add_argument(
        "--with-scene",
        action="store_true",
        help="Include the reviewed current scene in the last event. Does not import chat logs.",
    )
    parser.add_argument(
        "--with-hero-details",
        action="store_true",
        help="Import reviewed hero backstories, earlier names and poses. Check them for private details first.",
    )
    args = parser.parse_args()
    if args.apply and not (args.profile / "plugins/gm/plugin.py").is_file():
        parser.error("Install GM in the target profile first")
    print(
        text(
            transfer(
                args.source,
                args.profile / "ely.db",
                args.party,
                args.campaign,
                apply=args.apply,
                with_facts=args.with_facts,
                with_characters=args.with_characters,
                with_habits=args.with_habits,
                with_housing=args.with_housing, with_hiding_places=args.with_hiding_places,
                with_health=args.with_health,
                with_deadlines=args.with_deadlines,
                with_rumors=args.with_rumors,
                with_visits=args.with_visits,
                with_law=args.with_law,
                with_channels=args.with_channels,
                with_story=args.with_story,
                with_scene=args.with_scene,
                with_concept=args.with_concept,
                with_hero_details=args.with_hero_details,
                with_family=args.with_family,
                with_documents=args.with_documents,
                with_knowledge=args.with_knowledge,
                with_promises=args.with_promises,
            )
        )
    )
