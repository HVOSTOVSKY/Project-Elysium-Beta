"""Keep an NPC's named possessions separate from hero stacks."""

import json
import re
from collections import Counter

from . import inventory

LIMIT = 100
SEPARATOR = re.compile(r"\s+\+\s+|[,、，]")


def listing(items):
    if any(
        SEPARATOR.search(item) or item.startswith(("[", ".")) or item.endswith(".")
        for item in items
    ):
        return json.dumps(items, ensure_ascii=False)
    return ", ".join(items)


def assign(npc, raw, *, append=False):
    from .campaigns import checked, public

    if isinstance(raw, str):
        raw = public(checked(raw, 12000))
        if raw.startswith("["):
            raw = json.loads(raw)
        else:
            raw = [
                part.strip(" .") for part in SEPARATOR.split(raw) if part.strip(" .")
            ]
    if not isinstance(raw, list):
        raise ValueError("invalid inventory")
    items = list(npc.get("inventory", [])) if append else []
    for value in raw:
        name = public(checked(value, 80))
        if not name:
            raise ValueError("empty item")
        if name not in items:
            items.append(name)
    if len(items) > LIMIT:
        raise ValueError("full inventory")
    if items:
        npc["inventory"] = items
    else:
        npc.pop("inventory", None)
    if not append:
        for key in ("dirty", "damage_by_item"):
            if key in npc:
                if key == "dirty":
                    npc[key] = [item for item in npc[key] if item in items]
                else:
                    npc[key] = {k: v for k, v in npc[key].items() if k in items}


def contacts(s):
    from .scene_runtime import available, company

    selected = company(s)
    return [
        {"name": who, "contact": row}
        for who, row in s.get("npcs", {}).items()
        if available(s, who) and (selected is None or who in selected)
    ]


def give(s, actor, npc, items, *, carried=True):
    from . import wardrobe
    from .handoff import _condition

    known = npc.get("inventory", [])
    if len(known) + len(items) > LIMIT:
        raise ValueError("full inventory")
    for item, qty in items.items():
        if qty != 1 or item in known or len(item) > 80:
            raise ValueError("ambiguous transfer")
        if not actor["bag"].get(item):
            if carried or inventory.held(actor, item) != 1:
                raise ValueError("missing carried item")
            if item in actor.get("stash", ()):
                if not wardrobe.near(s):
                    raise ValueError("unreachable storage")
            elif wardrobe.locked(s, item):
                raise ValueError("locked item")
        if (
            s.get("things", {}).get(item, {}).get("slot")
            and inventory.held(actor, item) != 1
        ):
            raise ValueError("ambiguous garment")
    for item in items:
        if actor["bag"].get(item):
            inventory.consume(actor, item)
        elif item in actor.get("stash", ()):
            actor["stash"].remove(item)
        else:
            slot = next(k for k, v in actor["gear"].items() if v == item)
            del actor["gear"][slot]
            if item in actor.get("from_closet", ()):
                actor["from_closet"].remove(item)
        if not inventory.held(actor, item):
            _condition(actor, npc, item)
    npc["inventory"] = [*known, *items]


def receive(s, actor, npc, item):
    from .handoff import _condition

    if inventory.held(actor, item) or item not in npc.get("inventory", ()):
        raise ValueError("ambiguous ownership")
    updated = {"bag": actor["bag"].copy()}
    inventory.give(s, updated, item)
    actor["bag"] = updated["bag"]
    npc["inventory"].remove(item)
    if not npc["inventory"]:
        npc.pop("inventory")
    _condition(npc, actor, item)


VERBS = re.compile(
    r"(?P<subject>.{1,80}?) (?:передал[аи]?|отдал[аи]?|подарил[аи]?|вернул[аи]?|"
    r"протянул[аи]?|протягиваешь|передаешь|отдаешь|отдаете|передаете|"
    r"gave|gives?|hand(?:ed|s)?|return(?:ed|s)?|pass(?:ed|es)?) (?P<object>.+)"
)


def _dative(who):
    if not re.fullmatch(r"[а-я]{2,}", who):
        return who
    if who.endswith("ия"):
        return who[:-1] + "и"
    return who[:-1] + {"а": "е", "я": "е", "й": "ю", "ь": "ю"}.get(
        who[-1], who[-1] + "у"
    )


def address_forms(person):
    """Return valid addresses and all spellings that could cause a collision."""
    from .knowledge import roster_key

    record = person.get("contact", person)
    past = record.get("former_names", [])
    if isinstance(past, str):
        past = [past]
    if not isinstance(past, list) or any(not isinstance(old, str) for old in past):
        raise ValueError("invalid name history")
    full = {roster_key(person["name"])}
    former = {roster_key(old) for old in past if old.strip()}
    if "contact" not in person:
        if person.get("player"):
            full.add(roster_key(str(person["player"])))
        if not past and person.get("aka"):
            full.add(roster_key(str(person["aka"])))
        full.update(former)
    # A first name or a contact's earlier identity cannot authorize a transfer.
    possible = full | former
    possible.update(name.partition(" ")[0] for name in tuple(possible))
    return full | {_dative(n) for n in full}, possible | {_dative(n) for n in possible}


def _unambiguous_contacts(s, people):
    from .knowledge import roster_key

    # Count people before looking at possessions. One person may have several
    # aliases that normalize to the same name.
    names: Counter[str] = Counter()
    try:
        for person in (s, *s.get("heroes", {}).values(), *people):
            _, possible = address_forms(person)
            names.update(possible)
    except ValueError:
        return []
    recipients = []
    for person in people:
        key = roster_key(person["name"])
        if names[key] == names[_dative(key)] == 1:
            recipients.append(person)
    return recipients


def _phrases(line, actor, who):
    """Match a complete sentence with one explicit donor, recipient and object."""
    if match := VERBS.fullmatch(line):
        subject, rest = match.groups()
        if subject in ("ты", "вы", "you", actor):
            names = {who, _dative(who)}
            outgoing = True
        elif subject == who:
            names = {"тебе", "вам", "you", _dative(actor), actor}
            outgoing = False
        else:
            return
        for name in names:
            if rest.startswith(name + " "):
                yield outgoing, rest[len(name) + 1 :]
            for tail in (" " + name, " to " + name):
                if rest.endswith(tail):
                    yield outgoing, rest[: -len(tail)]
        return
    for outgoing, source, target in ((True, "あなた", who), (False, who, "あなた")):
        for particle in "はが":
            head = source + particle + target + "に"
            if line.startswith(head) and line.endswith(("を渡した", "を返した")):
                yield outgoing, line[len(head) : -4]
    for outgoing, source, target in ((True, "你", who), (False, who, "你")):
        for verb in ("交给了", "还给了", "递给了", "送给了", "给了"):
            head = source + "把"
            tail = verb + target
            if line.startswith(head) and line.endswith(tail):
                yield outgoing, line[len(head) : -len(tail)]
            head = source + verb + target
            if line.startswith(head):
                yield outgoing, line[len(head) :]


def observe(s, last, goods, *, inventory_labels=None):
    from . import scene_inventory, scene_reports
    from .knowledge import roster_key

    actor_name = last.get("actor", s["name"])
    actor = s if actor_name == s["name"] else s.get("heroes", {}).get(actor_name)
    if not actor or actor.get("dead") or actor.get("hp", 0) <= 0:
        return []
    people = contacts(s)
    if not people and not inventory_labels:
        return []
    recipients = _unambiguous_contacts(s, people)
    heroes = {roster_key(name) for name in (s["name"], *s.get("heroes", {}))}
    heroes.update(_dative(name) for name in tuple(heroes))
    people = [
        p
        for p in people
        if not {roster_key(p["name"]), _dative(roster_key(p["name"]))} & heroes
    ]
    notes = []
    seen = set()
    sentences = list(scene_reports.sentences(last["text"]))
    for i, sentence in enumerate(sentences):
        line = roster_key(sentence)
        if len(line) > 280 or scene_reports._UNCERTAIN.search(line):
            continue
        if inventory_labels:
            receipt = scene_inventory.resolve(
                s, actor, sentence, goods, inventory_labels, seen, people,
                sentences[i + 1] if i + 1 < len(sentences) else "",
            )
            if receipt:
                notes.append(receipt)
                continue
        choices = set()
        for person in recipients:
            who = person["name"]
            for outgoing, raw in _phrases(
                line, roster_key(actor_name), roster_key(who)
            ):
                pool = (
                    inventory.owned(actor)
                    if outgoing
                    else person["contact"].get("inventory", ())
                )
                for item in inventory.matches(raw, pool, goods):
                    choices.add((outgoing, who, item))
        if len(choices) != 1:
            continue
        outgoing, who, item = choices.pop()
        if item in seen:
            continue
        npc = s["npcs"][who]
        try:
            if outgoing:
                give(s, actor, npc, {item: 1}, carried=False)
            else:
                receive(s, actor, npc, item)
        except ValueError:
            continue
        seen.add(item)
        source, target = (actor_name, who) if outgoing else (who, actor_name)
        notes.append(f"{source} → {target} · {goods.get(item, item)}")
    return notes


def brief(state):
    people = contacts(state)
    return {
        "possessions": {
            "hero": list(dict.fromkeys(inventory.owned(state)))[:18],
            "nearby": {
                row["name"]: row["contact"]["inventory"][:8]
                for row in people[:6]
                if row["contact"].get("inventory")
            },
        }
    }
