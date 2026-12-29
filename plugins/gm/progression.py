"""Personal spellbooks, combat casting, mana recovery and physical training."""

import re

from . import daily, hospital


def magic_world(era, setting):
    return era.casefold() in {"fantasy", "фэнтези", "奇幻", "ファンタジー"} or bool(
        re.search(
            r"\b(?:magic(?:al)?|sorcery|wizards?|магия|магическ\w+|колдовств\w*|чароде\w+|волшебств\w*)\b|魔法|魔術|魔术",
            setting,
            re.I,
        )
    )


def initialize(s, actor):
    if "mana_max" not in actor and magic_world(s.get("era", ""), s.get("world", "")):
        actor.update(mana_max=10, mana=10)


def actions(s, fighting=False):
    if not fighting and daily.enabled(s, "training"):
        yield "train"
    if daily.enabled(s, "magic") and s.get("mana_max", 0) > 0:
        if not fighting:
            yield "learn"
            if s.get("spells"):
                yield "forget"
        yield "cast"


def duration(verb, arg):
    if verb == "train":
        if not re.fullmatch(r"[0-9]{1,3}m?", arg or "60"):
            raise ValueError
        minutes = int(arg.removesuffix("m") or 60)
        if not 1 <= minutes <= 180:
            raise ValueError
        return minutes
    return {"cast": 1, "forget": 0, "learn": 60}[verb]


def learn(actor, title, cost, school):
    from .table import name, require

    book = actor.setdefault("spells", {})
    key = name(title).casefold()
    require(len(book) < 100 and key not in book and "|" not in key)
    require(type(cost) is int and 1 <= cost <= 10)
    book[key] = {"cost": cost, "school": name(school, 30) if school else ""}
    return key


def perform(s, verb, arg, lines):
    from .table import name, require

    if verb == "train":
        minutes = duration(verb, arg)
        s["fitness"] = min(100, s.get("fitness", 0) + max(1, (minutes * 5 + 30) // 60))
        result = f"{s['fitness']}/100"
        if daily.enabled(s, "needs"):
            needs = s["needs"] = daily.needs(s)
            needs["усталость"] = min(
                100, needs["усталость"] + max(1, (minutes * 12 + 30) // 60)
            )
            if needs["усталость"] >= 80:
                s.setdefault("wounds", []).append(s["turn"])
                s.setdefault("injuries", []).append(
                    hospital.injury(
                        lines["strain"], 1, s["hour"] * 60 + s.get("minute", 0), turn=s["turn"]
                    )
                )
                result += " · " + lines["strain"]
        return result
    fields = [f.strip() for f in arg.split("|")]
    title = name(fields[0]).casefold()
    if verb == "learn":
        require(len(fields) <= 3)
        cost = fields[1] if len(fields) > 1 else ""
        school = fields[2] if len(fields) == 3 else ""
        if cost and not cost.isdecimal():
            require(len(fields) == 2 and not re.search(r"\d", cost))
            cost, school = "", cost
        return learn(s, title, int(cost or "2"), school)
    if verb == "forget":
        require(len(fields) == 1 and title in s.get("spells", {}))
        del s["spells"][title]
        return title
    return cast(s, title, fields[1:], lines)


def cast(s, title, targets, lines):
    from . import table

    order = s.get("initiative", [])
    enemy = None
    if order:
        table.require(len(targets) == 1 and order[0] == s["name"])
        table.require(targets[0] in order and targets[0] in s["enemies"])
        enemy = s["enemies"][targets[0]]
    else:
        table.require(not targets)
    spell = s.get("spells", {}).get(title)
    cost = spell["cost"] if spell else 4
    paid = min(s.get("mana", 0), cost)
    s["mana"] = s.get("mana", 0) - paid
    difficulty = (enemy["defence"] if enemy else 11) + (0 if spell else 2)
    record = {
        "title": title,
        "paid": paid,
        "cost": cost,
        "known": bool(spell),
        "target": targets[0] if order else "",
        "damage": 0,
        "success": False,
    }
    s["last_cast"] = record
    if paid == cost:
        check = table.test_roll(s, s, "mind", "d20", difficulty)
        s["rolls"] = [check]
        record["success"] = check["success"]
        outcome = lines["spell_hit" if check["success"] else "spell_miss"]
        if enemy and check["success"]:
            damage = table.roll("2d6" if check["critical"] else "d6").total + cost // 2
            record["damage"] = min(damage, enemy["hp"])
            enemy["hp"] -= record["damage"]
            outcome += f" · {targets[0]} −{record['damage']} HP"
    else:
        outcome = lines["spell_empty"]
    if order:
        from . import initiative

        initiative.sync(s, advance=True)
    return f"{title} · {outcome} · {s['mana']}/{s['mana_max']} MP"


def bonus(s, actor, trait):
    value = actor.get("fitness", 0) if daily.enabled(s, "training") else 0
    if trait == "тело":
        return int(value >= 60) + int(value >= 85)
    return int(trait == "ловкость" and value >= 85)


def tick(s, old, new, verb):
    for actor in (s, *s.get("heroes", {}).values()):
        if (
            daily.enabled(s, "training")
            and actor.get("fitness")
            and not (actor is s and verb == "train")
        ):
            actor["fitness"] = max(0, actor["fitness"] - (new // 1440 - old // 1440))
        top = actor.get("mana_max", 0)
        if not top or not daily.enabled(s, "magic") or actor.get("hp", 0) <= 0:
            continue
        if actor is s and verb == "rest" and new - old >= 360:
            actor.update(mana=top, mana_minutes=0)
        elif actor.get("mana", 0) < top:
            gained, remainder = divmod(actor.get("mana_minutes", 0) + new - old, 60)
            actor["mana"] = min(top, actor.get("mana", 0) + gained)
            actor["mana_minutes"] = remainder if actor["mana"] < top else 0
        else:
            actor["mana_minutes"] = 0
