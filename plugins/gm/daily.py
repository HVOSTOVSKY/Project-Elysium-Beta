"""Needs, daily routines, campaign switches and presentation of established facts."""

import re

from . import circles, knowledge, promises
from . import routines as plans

_SPOKEN = {
    "wash": (
        r"(?:я )?(?:принимаю (?:душ|ванну)|моюсь|умываюсь)|принять (?:душ|ванну)|умыться|помыться",
        r"(?:i )?(?:take a (?:bath|shower)|shower|wash my face)",
        r"(?:私は)?(?:シャワーを浴び(?:る|ます)|お風呂に入(?:る|ります)|顔を洗(?:う|います))",
        r"我?(?:洗澡|洗脸|淋浴)",
    ),
    "drink": (
        r"(?:я )?(?:пью|выпиваю) (?:воду|воды|стакан воды)|выпить воды",
        r"(?:i )?drink (?:some |a glass of )?water",
        r"(?:私は)?水を飲(?:む|みます)",
        r"我?喝(?:一杯)?水",
    ),
    "eat": (
        r"(?:я )?(?:съедаю|ем) (?:сухой )?паек|съесть (?:сухой )?паек",
        r"(?:i )?eat (?:a|my|one) ration",
        r"(?:私は)?保存食を食べ(?:る|ます)",
        r"我?吃(?:一份)?口粮",
    ),
}


def spoken(message):
    """Only explicit actions use a supply or wash off makeup without a roll."""
    line = " ".join(message.casefold().replace("ё", "е").split()).rstrip(".!。！")
    for action, patterns in _SPOKEN.items():
        if any(re.fullmatch(pattern, line) for pattern in patterns):
            return action
    return None


ECONOMY = {
    "jobs": ("Работа", ("hire", "shift", "quit", "promote")),
    "housing": ("Жильё", ("rent", "stash", "take", "leavehome", "hidehome", "searchhome")),
    "credit": ("Кредиты", ("borrow",)),
    "crafting": ("Ремесло", ("recipe", "craft")),
}
SYSTEMS = {
    **ECONOMY,
    "social": ("Игровая лента", ("social",)),
    "broadcasts": ("Эфиры", ("broadcast",)),
    "correspondence": ("Переписка", ("message", "reply")),
    "magic": ("Магия", ("learn", "forget", "cast")),
    "education": ("Учёба", ("education",)),
    "training": ("Тренировки", ("train",)),
    "languages": ("Языки", ("lesson",)),
    "calendar": ("Дни рождения", ("birthday",)),
    "favors": ("Обещания", ("promise", "favor", "fulfill", *promises.ACTIONS)),
    "reputation": ("Репутация", ("rumor", "rumor_local", "deny", "seed", "hush", *circles.ACTIONS, *knowledge.ACTIONS)),
    "bank": ("Банк", ("deposit", "withdraw")),
    "law": ("Закон", ("court",)),
    "illness": ("Болезни", ("illness",)),
    "addiction": ("Привычки", ("habit", "relapse")),
    "needs": ("Потребности", ("drink", "wash")),
    "seasonal": ("Одежда по сезону", ()),
    "seasons": ("Влияние погоды", ()),
    "routine": ("Распорядок", ("schedule",)),
    "projects": ("Планы персонажей", ("plan",)),
}
NEEDS = {
    "голод": 0,
    "жажда": 0,
    "усталость": 0,
    "туалет": 0,
    "гигиена": 100,
    "боль": 0,
    "стресс": 0,
}
# Tenths of a point per hour. A whole point takes 600 minute units.
UNIT = 600
AWAKE = {
    "голод": 40,
    "жажда": 60,
    "туалет": 45,
    "гигиена": -20,
    "усталость": 30,
    "боль": -30,
    "стресс": -10,
}
ASLEEP = {
    "голод": 15,
    "жажда": 20,
    "туалет": 8,
    "гигиена": -10,
    "усталость": -120,
    "боль": -50,
    "стресс": -30,
}


def enabled(s, system):
    return system not in s.get("disabled", [])


def allowed(s, verb):
    return all(
        enabled(s, key) or verb not in verbs for key, (_, verbs) in SYSTEMS.items()
    )


def needs(hero):
    return {
        **NEEDS,
        "голод": min(100, hero.get("hunger", 0) * 20),
        **hero.get("needs", {}),
    }


def set_need(hero, key, value):
    hero.setdefault("needs", {})[key] = value
    hero.get("need_remainders", {}).pop(key, None)
    if key == "голод":
        hero["hunger"] = value // 20
        hero.pop("starvation_minutes", None)


def _drift(hero, awake, asleep, verb):
    data = hero["needs"] = needs(hero)
    fractions = hero.setdefault("need_remainders", {})
    hungry = 0
    for key, rate in AWAKE.items():
        if key == "усталость" and verb == "train":
            continue
        value = data[key] * UNIT + fractions.get(key, 0)
        limit = 100 * UNIT
        for minutes, speed in ((awake, rate), (asleep, ASLEEP[key])):
            if key == "голод":
                hungry += max(0, minutes - (limit - value + speed - 1) // speed)
            value = min(limit, max(0, value + speed * minutes))
        if key == "усталость" and asleep:
            value = max(5 * UNIT, value)
        data[key], fractions[key] = divmod(value, UNIT)
    hero["hunger"] = data["голод"] // 20
    if hero.get("ward") or verb in {"hospital", "admit"}:
        for key in ("голод", "жажда", "усталость"):
            set_need(hero, key, 0)
    elif verb == "eat":
        set_need(hero, "голод", 0)
    elif hungry:
        damage, hero["starvation_minutes"] = divmod(
            hero.get("starvation_minutes", 0) + hungry, 60
        )
        hero["hp"] = max(0, hero["hp"] - damage)


def tick_needs(state, old, new, verb):
    span = new - old
    if not span and verb not in {"drink", "wash"}:
        return
    deep_night = old + ((180 - old) % 1440 or 1440)
    night = span - 60 if span >= 300 and deep_night < new else 0
    for hero in (state, *state.get("heroes", {}).values()):
        if hero.get("dead"):
            continue
        action = verb if hero is state else ""
        asleep = span if action == "rest" else night
        if span:
            _drift(hero, span - asleep, asleep, action)
    if verb in {"drink", "wash"}:
        key = "жажда" if verb == "drink" else "гигиена"
        set_need(state, key, NEEDS[key])


def schedule(s, arg):
    name, _, raw = arg.partition("|")
    npc = s["npcs"].get(name)
    if not npc:
        raise ValueError("unknown character")
    plans.assign(s, name, npc, raw)
    return name


def routines(s, new):
    from .campaigns import Party

    if not enabled(s, "routine"):
        return
    from . import visits

    party = Party(s)
    for name, npc in s["npcs"].items():
        if guest := visits.active(s, name):
            npc["location"] = guest["place"]
        elif plans.planned(npc):
            npc["location"] = plans.current(party, npc, new)


def lore(s):
    return [
        {
            "id": n.get("id", i),
            "text": " · ".join(filter(None, [n["subject"], n["note"]])),
            "status": n.get("status", "confirmed"),
            "pinned": bool(n.get("pinned")),
        }
        for i, n in enumerate(s.get("notes", []), 1)
    ]


def migrate_notes(s):
    notes = s.setdefault("notes", [])
    for index, n in enumerate(notes, 1):
        n.setdefault("id", index)
    s["note_id"] = max([s.get("note_id", 0), *(n["id"] for n in notes)])
    return notes
