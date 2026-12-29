"""Resolve a family journal entry against an unambiguous, existing cast."""

import re

from . import kinship
from .knowledge import roster_key

RECORDS = {
    "семья",
    "родство",
    "связь",
    "bond",
    "кровь",
    "family",
    "kinship",
    "家族",
    "親族",
    "家人",
    "亲属",
}
_LEVEL = re.compile(
    r"(тепло|напряжение|напр|warmth|tension|親密度|緊張度|亲密度|紧张度)\s*([+−-]?\d{1,3})",
    re.I,
)
_PAIR = re.compile(r"(?:связь|bond)\s+(.+?)\s+[—–-]\s+(.+?)\s*\(([^()]+)\)", re.I)


def resolve(names, raw):
    found = [n for n in names if roster_key(n) == roster_key(raw)]
    if len(found) != 1:
        raise ValueError("unknown or ambiguous name")
    return found[0]


def relation(state, hero, who, role, basis=""):
    if not basis:
        for code, names in kinship.BASIS.items():
            for name in names:
                if roster_key(role).endswith(" " + roster_key(name)):
                    role = role[: -len(name)].strip()
                    basis = code
                    break
    kind, sep, other = role.partition("/")
    if sep:
        kinship.lookup(kinship.ROLES, other)
    elif who in hero.get("kinship", {}) and kind.casefold().startswith(
        ("как ", "like ")
    ):
        raise ValueError("explicit relationship already recorded")
    kinship.link(state, hero, who, kind.strip(), basis)


def record(party, key, value, selected=""):
    s = party.state
    heroes = {h["name"]: h for h in (s, *s.get("heroes", {}).values())}
    names = list(heroes) + list(s["npcs"])
    if selected and (not isinstance(selected, str) or selected not in heroes):
        raise ValueError("unknown hero")
    default = heroes[selected or s["name"]]
    raw = key.partition(" ")[2]
    if match := _PAIR.fullmatch(value):
        left, right = (resolve(names, match[i]) for i in (1, 2))
        if (left in heroes) == (right in heroes):
            raise ValueError("expected a hero and a relative")
        actor, relative = (left, right) if left in heroes else (right, left)
        if (
            raw
            and roster_key(raw) not in {"мира", "мир", "world"}
            and resolve(names, raw) not in (left, right)
        ):
            raise ValueError("wrong subject")
        relation(s, heroes[actor], relative, match[3])
        return
    subject = resolve(names, raw or default["name"])
    hero = heroes.get(subject, default)
    who = subject if subject not in heroes else ""
    if value.casefold() in {
        "сброс",
        "сбросить",
        "reset",
        "解除",
        "清除",
        "-",
        "–",
        "—",
    }:
        if who:
            kinship.link(s, hero, who, "remove")
        elif hero.get("kinship"):
            for relative in list(hero["kinship"]):
                kinship.link(s, hero, relative, "remove")
        else:
            raise ValueError("no relatives")
        return
    if value.startswith(("-", "–", "—")):
        kinship.link(s, hero, resolve(s["npcs"], value[1:]), "remove")
        return
    if not who:
        prefix, sep, rest = value.replace("：", ":", 1).partition(":")
        if sep:
            who = resolve(s["npcs"], prefix)
            value = rest.strip()
    parts = [x.strip() for x in value.split("|")]
    if not all(parts) or len(parts) > 3:
        raise ValueError("invalid family entry")
    if who:
        if who in hero.get("kinship", {}):
            if value.casefold() in {
                "секрет снят",
                "clear secret",
                "秘密を解除",
                "清除秘密",
            }:
                hero.get("_family_notes", {}).pop(who, None)
                return
            if note := re.fullmatch(
                r"(?:секрет|secret|秘密)\s*[:：]\s*(.{1,160})", value, re.I
            ):
                hero.setdefault("_family_notes", {})[who] = note[1]
                return
        if change := _LEVEL.fullmatch(parts[0]):
            row = hero.get("kinship", {}).get(who)
            if not row or len(parts) > 2:
                raise ValueError("missing relative or invalid note")
            field = (
                "warmth"
                if change[1].casefold() in ("тепло", "warmth", "親密度", "亲密度")
                else "tension"
            )
            kinship.nudge(row, party.day, field, int(change[2].replace("−", "-")))
            return
    else:
        matches = [
            n for n in s["npcs"] if roster_key(parts[0]).endswith(" " + roster_key(n))
        ]
        if len(matches) == 1 and all(
            roster_key(parts[0]) != roster_key(n) for n in s["npcs"]
        ):
            who = matches[0]
            parts[0] = parts[0][: -len(who)].strip()
        else:
            who = resolve(s["npcs"], parts.pop(0))
    if len(parts) not in (1, 2):
        raise ValueError("invalid family relation")
    relation(s, hero, who, *parts)
