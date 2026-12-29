"""Apply only confirmed family interactions to the acting hero."""

import re

from . import family_language as language
from . import kinship, rumors

_CARE = re.compile(
    r"\b(?:hugged|comforted|consoled|cared for|обнял[аи]?|утешил[аи]?|позаботил(?:ся|ась|ись)|приготовил[аи]? ужин)\b|抱きしめた|慰めた|拥抱了|安慰了"
)
_QUARREL = re.compile(
    r"\b(?:shouted at|yelled at|argued with|slammed the door|накричал[аи]?|наорал[аи]?|хлопнул[аи]? дверью|поссорил(?:ся|ась|ись))\b|怒鳴った|喧嘩した|大喊|吵架了"
)
_REVEAL = re.compile(
    r"(?:learned your secret|discovered your secret|узнал[аи]? (?:твою тайну|твой секрет)|あなたの秘密を知った|发现了你的秘密)"
)


def observe(party, last, labels):
    state = party.state
    actor = last.get("actor", state["name"])
    hero = state if actor == state["name"] else state.get("heroes", {}).get(actor)
    if not hero or not state["npcs"]:
        return []
    added = []
    changes = {}
    leaks = set()
    cast = language.aliases(state["npcs"])
    people = language.aliases((state["name"], *state.get("heroes", {})))
    for line in language.confirmed(last["text"]):
        if any(
            language.mentions(line, people, other)
            for other in (state["name"], *state.get("heroes", {}))
            if other != actor
        ):
            continue
        if len(added) < 3 and (hit := language.match(line, cast, actor)):
            who, role, basis = hit
            if (
                who
                and who not in hero.get("kinship", {})
                and who not in hero.get("declined_kin", {})
            ):
                kinship.link(state, hero, who, role, basis)
                added.append(
                    f"{labels['title']} · {actor} · {who} · {kinship.ROLES[role][labels['index']]}"
                )
        kin = [
            who for who in hero.get("kinship", {}) if language.mentions(line, cast, who)
        ]
        if len(kin) != 1:
            continue
        who = kin[0]
        if who in hero.get("_family_notes", {}) and _REVEAL.search(line):
            leaks.add(who)
        if not (
            rumors.named(line, actor)
            or re.match(r"^(?:you |ты |вы |あなた[がは]|你)", line)
        ):
            continue
        if _QUARREL.search(line):
            changes[who] = "tension"
        elif _CARE.search(line):
            changes.setdefault(who, "warmth")
    steps = [
        (who, field, 3 if field == "warmth" else 4) for who, field in changes.items()
    ]
    steps.extend((who, "tension", 3) for who in sorted(leaks))
    for who, field, delta in steps:
        row = hero["kinship"][who]
        before = row[field]
        kinship.nudge(row, party.day, field, delta)
        if row[field] != before:
            added.append(f"{who} · {labels[field]} {row[field] - before:+d}")
    return added
