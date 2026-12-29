"""Keep a hero's leisure interests, practice and stress relief together."""

import re

from . import daily

RECORDS = {"hobby", "хобби", "趣味", "爱好"}
_DURATION = re.compile(r"([0-9]{1,3})\s*(?:min|мин|分|分钟)", re.I)


def restore(hero, world):
    from .table import name, require

    rows = world.get("хобби", {})
    require(isinstance(rows, dict))
    if hero["name"] not in rows:
        return
    row = rows[hero["name"]]
    require(isinstance(row, dict))
    xp = row.get("опыт", 0)
    day = row.get("день", 1)
    other = row.get("ещё", [])
    require(type(xp) is int and 0 <= xp <= 100)
    require(type(day) is int and 0 <= day <= 10**9)
    require(isinstance(other, list) and len(other) <= 3)
    hero["hobby"] = {
        "name": name(row.get("что"), 40),
        "experience": xp,
        "day": day,
        "other": [name(item, 40) for item in other],
    }


def record(party, key, value):
    from .table import name, person, require

    hero = person(party.state, name(key.partition(" ")[2], 40))
    if value.casefold() in {"-", "—", "–", "сброс", "clear", "リセット", "清除"}:
        hero.pop("hobby", None)
        return
    title, sep, duration = value.partition("|")
    title = name(title, 40)
    minutes = 60
    if sep:
        match = _DURATION.fullmatch(duration.strip())
        require(match)
        minutes = int(match[1])
        require(1 <= minutes <= 720)
    previous = hero.get("hobby", {})
    xp = min(100, previous.get("experience", 0) + max(1, minutes // 30))
    recent = [previous.get("name"), *previous.get("other", [])]
    hero["hobby"] = {
        "name": title,
        "experience": xp,
        "day": party.day,
        "other": [item for item in recent if item and item != title][:3],
    }
    if daily.enabled(party.state, "needs"):
        stress = daily.needs(hero)["стресс"]
        daily.set_need(hero, "стресс", max(0, stress - (8 if xp == 100 else 6)))


def describe(state, hero, labels):
    hobby = hero.get("hobby")
    if not hobby:
        if daily.enabled(state, "needs") and daily.needs(hero)["стресс"] >= 70:
            return labels["hobby_hint"]
        return ""
    xp = hobby["experience"]
    title = labels["hobby_mastered" if xp == 100 else "hobby"]
    line = f"{title} · {hobby['name']} · {xp}/100"
    if hobby["other"]:
        line += " · " + labels["hobby_other"] + " " + ", ".join(hobby["other"])
    return line
