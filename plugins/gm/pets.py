"""Keep a companion on its owner's sheet and age every companion on the party clock."""

import zlib

from . import hero_habits, housing

RECORDS = {"pet", "питомец", "ペット", "宠物"}
SPECIES = (
    "cat кот кошка 猫 ねこ",
    "dog собака пёс пес 犬 狗",
    "kitten котёнок котенок 子猫 小猫",
    "puppy щенок 子犬 小狗",
    "rabbit кролик うさぎ 兎 兔 兔子",
    "hamster хомяк ハムスター 仓鼠",
    "parrot попугай オウム インコ 鹦鹉",
    "ferret хорёк хорек フェレット 雪貂",
    "lizard ящерица トカゲ 蜥蜴",
    "snake змея ヘビ 蛇",
    "rat крыса ネズミ 老鼠",
    "raven ворон カラス 乌鸦",
    "horse лошадь конь кобыла 馬 马",
    "wolf волк 狼",
    "fox лиса キツネ 狐 狐狸",
    "turtle черепаха カメ 亀 乌龟",
)
KINDS = {word: group.split()[0] for group in SPECIES for word in group.split()}


def at_home(state, owner):
    place = state["location"]
    if owner.get("home"):
        return housing.contains(owner["home"], place) or place in owner["home"].get(
            "rooms", {}
        )
    if any(
        housing.contains(h.get("home"), place)
        for h in (state, *state.get("heroes", {}).values())
    ):
        return False
    return hero_habits.at_home(owner, place)


def record(party, key, value):
    from .table import name, person, require

    owner = person(party.state, name(key.partition(" ")[2], 40))
    old = owner.get("pet", {})
    if value.casefold() in {
        "-",
        "—",
        "–",
        "нет",
        "потерялся",
        "умер",
        "remove",
        "なし",
        "移除",
    }:
        require(old)
        del owner["pet"]
        return
    parts = value.split("|")
    require(len(parts) <= 2)
    head = parts[0].strip()
    kind, _, nick = head.partition(" ")
    kind = kind.casefold()
    if old and old["name"].casefold() == head.casefold():
        kind, nick = old["kind"], old["name"]
    require(kind in KINDS)
    nick = name(nick.strip(' ,.:«»"') or kind, 30)
    if old.get("kind") != kind or old.get("name") != nick:
        owner["pet"] = {
            "name": nick,
            "kind": kind,
            "temper": "",
            "hunger": 20,
            "bond": 60,
            "fed": party.total(),
        }
    if len(parts) == 2 and parts[1].strip():
        owner["pet"]["temper"] = name(parts[1], 80)


def tick(party, old, labels):
    state = party.state
    now = party.total()
    notes = []
    for owner in (state, *state.get("heroes", {}).values()):
        pet = owner.get("pet")
        if not pet:
            continue
        elapsed = now - max(old, pet.get("through", old))
        if elapsed <= 0:
            continue
        before = pet["hunger"]
        carry = pet.get("carry", 0)
        gain, remainder = divmod(carry + 3 * elapsed, 60)
        pet["through"] = now
        pet["hunger"] = min(100, before + gain)
        pet["carry"] = remainder if pet["hunger"] < 100 else 0
        if pet["hunger"] < 80:
            continue
        until = max(0, ((80 - before) * 60 - carry + 2) // 3)
        days, pet["hungry_minutes"] = divmod(
            pet.get("hungry_minutes", 0) + elapsed - until, 1440
        )
        pet["bond"] = max(0, pet["bond"] - 3 * days)
        day = now // 1440
        if pet.get("alert_day") != day and at_home(state, owner):
            pet["alert_day"] = day
            group = KINDS[pet["kind"]]
            actions = labels[group if group in ("cat", "dog") else "other"]
            choice = zlib.crc32(f"{party.key}|{day}".encode()) % len(actions)
            notes.append(f"{owner['name']} · {pet['name']} · {actions[choice]}")
    return notes


def brief(state):
    if not state.get("pet") or not at_home(state, state):
        return {}
    return {
        "pet": {
            k: state["pet"][k] for k in ("name", "kind", "temper", "hunger", "bond")
        }
    }


def describe(owner, labels):
    pet = owner.get("pet")
    if not pet:
        return ""
    return " · ".join(
        filter(
            None,
            (
                labels["title"],
                f"{pet['name']} ({pet['kind']})",
                pet["temper"],
                f"{labels['hunger']} {pet['hunger']}/100",
                f"{labels['bond']} {pet['bond']}/100",
            ),
        )
    )


def feed(pet, minute):
    if pet["hunger"]:
        pet["bond"] = min(100, pet["bond"] + 2)
    pet.update(hunger=0, carry=0, hungry_minutes=0, fed=minute)


def care(owner, action, minute, labels):
    pet = owner["pet"]
    if action == "feed":
        feed(pet, minute)
        result = labels["fed"]
    elif action == "play":
        pet["bond"] = min(100, pet["bond"] + 3)
        result = labels["played"]
    else:
        raise ValueError("unknown care action")
    return f"{owner['name']} · {pet['name']} · {result}"
