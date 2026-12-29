"""Inventory limits, ownership and reversible equipment changes."""

import re

from .mailbox import DEVICE

BACKPACK_CAP = 18
WARDROBE_CAP = 60
STACK_MAX = 8


def resolve(state, item):
    """Keep the spelling from the save. Never guess between legacy duplicates."""
    keys = set(state.get("things", ())) | set(state.get("wardrobe_catalog", ()))
    for hero in (state, *state.get("heroes", {}).values()):
        keys.update(hero.get("bag", ()))
        keys.update(hero.get("gear", {}).values())
        keys.update(hero.get("stash", ()))
    if item in keys:
        return item
    folded = item.casefold()
    matches = [key for key in keys if key.casefold() == folded]
    if len(matches) > 1:
        raise ValueError("ambiguous item name")
    return matches[0] if matches else item


def capacity(s, actor):
    bag = actor["bag"]
    wardrobe = pack = 0
    for item, count in bag.items():
        if count < 0 or count > STACK_MAX:
            raise ValueError("invalid quantity")
        if s.get("things", {}).get(item, {}).get("slot"):
            wardrobe += count
        else:
            pack += count
    if wardrobe > WARDROBE_CAP or pack > BACKPACK_CAP:
        raise ValueError("inventory is full")


def give(s, actor, item):
    bag = actor["bag"]
    bag[item] = bag.get(item, 0) + 1
    capacity(s, actor)


def drop(actor, item):
    bag = actor["bag"]
    if not bag.get(item):
        matches = [k for k, v in bag.items() if v and item.casefold() in k.casefold()]
        if len(matches) != 1:
            raise ValueError("unknown or ambiguous item")
        item = matches[0]
    consume(actor, item)


def consume(actor, item, quantity=1):
    if not 0 < quantity <= actor["bag"].get(item, 0):
        raise ValueError("not available")
    actor["bag"][item] -= quantity
    if DEVICE.search(item):
        actor["device_lost"] = True


def equip(s, actor, item, remove=False):
    from .wardrobe import change

    if remove:
        change(s, actor, [], remove=item)
    else:
        if actor["bag"].get(item):
            register_garment(s, item)
        if item in actor.get("gear", {}).values():
            raise ValueError("already worn")
        if item not in actor.get("stash", ()) and not s.get("things", {}).get(
            item, {}
        ).get("slot"):
            raise ValueError("unknown slot")
        change(s, actor, [item])


_CLASSES = {
    "расходник": ("consumable", "potion", "消耗品", "消耗道具"),
    "еда": ("food", "食べ物", "食品", "食物"),
    "ключ": ("key", "鍵", "钥匙"),
    "документ": ("document", "書類", "文件"),
    "инструмент": ("tool", "道具", "工具"),
    "оружие": ("weapon", "武器"),
    "мусор": ("junk", "がらくた", "垃圾"),
    "игрушка": ("toy", "おもちゃ", "玩具"),
    "предмет": ("item", "material", "材料"),
    "шмот": ("clothes", "clothing", "equipment", "обувь", "одежда", "衣服", "装备"),
}
_KINDS = {value: key for key, names in _CLASSES.items() for value in (key, *names)}
_NAMES = {
    "ключ": r"\b(?:keys?|ключ\w*)\b|鍵|钥匙",
    "документ": r"\b(?:passport|document|letter|pass|map|паспорт\w*|пропуск\w*|документ\w*|письмо|карт[аы])\b|書類|文件|通行证",
    "оружие": r"\b(?:sword|bow|dagger|spear|меч\w*|лук|кинжал\w*)\b|剣|剑",
    "инструмент": r"\b(?:hammer|wrench|compass|молоток|компас)\b|方位磁石|指南针",
    "еда": r"\b(?:bread|apple|rice|soup|meat|cheese|хлеб\w*|яблок\w*|рис|суп|сыр|мясо|еда)\b|おにぎり|パン|面包|苹果|米饭",
    "расходник": r"\b(?:potion|tonic|elixir|scroll|medkit|medicine|зель\w*|эликсир\w*|свиток|аптечк\w*|лекарств\w*)\b|薬|药水|药品",
}
_MEDICINE = re.compile(r"\b(?:medkit|medicine|аптечк\w*|лекарств\w*)\b|薬|药品", re.I)


def category(item, info):
    if item in {"ration", "bandage"}:
        return "расходник"
    raw = info.get("kind", "").strip().casefold()
    if raw:
        return _KINDS.get(raw, "предмет")
    if info.get("slot"):
        return "шмот"
    for kind, pattern in _NAMES.items():
        if re.search(pattern, item, re.I):
            return kind
    # Earlier campaigns used a description alone to create a single-use story item.
    return "расходник" if info.get("about") or info.get("effects") else "предмет"


def register_garment(state, item):
    from . import wardrobe

    if item not in state.get("things", {}) and wardrobe.slot(state, item) != "прочее":
        wardrobe.register(state, item)


def define(state, item, *, about, slot, kind, effects, cursed, removable):
    """Amend a shared catalogue entry without moving or unlocking existing gear."""
    from . import wardrobe

    things = state.setdefault("things", {})
    old = things.get(item, {})
    mods = dict(old.get("effects", {}))
    for stat, value in effects.items():
        if value is None:
            if stat not in mods:
                raise ValueError("unknown modifier")
            del mods[stat]
        else:
            mods[stat] = value
    if kind and old.get("kind") and kind.casefold() not in _KINDS:
        kind = old["kind"]
    kind = kind or old.get("kind", "")
    previous = old.get("slot") or state.get("wardrobe_catalog", {}).get(item, {}).get(
        "slot"
    )
    heroes = (state, *state.get("heroes", {}).values())
    if (
        previous
        and slot
        and slot != previous
        and (
            item in state.get("wardrobe_catalog", {})
            or any(item in h.get("gear", {}).values() for h in heroes)
        )
    ):
        raise ValueError("slot in use")
    position = slot or previous or ""
    if not kind or _KINDS.get(kind.casefold()) == "шмот":
        inferred = wardrobe.slot(state, item)
        if not position and inferred != "прочее":
            position = inferred
        if position and not previous and not kind and inferred == "прочее":
            if category(item, {}) in {"ключ", "документ", "расходник", "еда"}:
                raise ValueError("incompatible slot")
    row = {
        **old,
        "about": about or old.get("about", ""),
        "slot": position,
        "effects": mods,
        "cursed": cursed or old.get("cursed", False),
        "removable": removable and old.get("removable", True),
        "kind": kind,
    }
    group = category(item, row)
    if position and group in {"еда", "расходник", "ключ", "документ", "мусор"}:
        raise ValueError("incompatible slot")
    if item in {"ration", "bandage"} and (mods or kind or position):
        raise ValueError("fixed item effect")
    if "сытость" in mods and group != "еда":
        raise ValueError("satiety needs food")
    if not position and ("тепло" in mods or (mods and not usable(group, row))):
        raise ValueError("incompatible effect")
    things[item] = row
    if position and not previous:
        for hero in heroes:
            if hero.get("bag", {}).get(item):
                capacity(state, hero)
    return row


def properties(item, info):
    kind = category(item, info)
    effects = dict(info.get("effects", {}))
    if kind == "еда":
        effects["сытость"] = max(5, min(100, effects.get("сытость") or 40))
    elif not info and _MEDICINE.search(item):
        effects["хп"] = 12
    return kind, effects


def usable(kind, info):
    return kind in {"еда", "расходник"} and not info.get("slot")


def describe(state, item, labels):
    info = state.get("things", {}).get(item, {})
    kind, effects = properties(item, info)
    parts = []
    for key, amount in effects.items():
        value = -amount if key == "сытость" else amount
        if type(value) is int and value:
            parts.append(f"{labels.get(key, key)} {value:+d}".replace("-", "−"))
    return {
        "kind": kind,
        "usable": usable(kind, info),
        "category": labels[kind],
        "effect": " · ".join(parts),
    }


def apply_effects(state, hero, item):
    from . import daily

    info = state.get("things", {}).get(item, {})
    kind, effects = properties(item, info)
    if not usable(kind, info):
        raise ValueError("not a consumable")
    for key, value in effects.items():
        if key == "хп":
            hero["hp"] = min(hero["max_hp"], max(0, hero["hp"] + value))
        elif key == "мана":
            hero["mana"] = min(
                hero.get("mana_max", 0), max(0, hero.get("mana", 0) + value)
            )
        elif key == "сытость":
            daily.set_need(hero, "голод", max(0, daily.needs(hero)["голод"] - value))
        elif key in {"тело", "ловкость", "ум", "дух"}:
            traits = hero.setdefault("traits", {})
            traits[key] = min(10, max(-10, traits.get(key, 0) + value))
        else:
            raise ValueError("unsupported effect")


def held(actor, item):
    return (
        actor.get("bag", {}).get(item, 0)
        + list(actor.get("gear", {}).values()).count(item)
        + actor.get("stash", []).count(item)
    )


def owned(actor):
    yield from (k for k, n in actor["bag"].items() if n)
    yield from actor.get("gear", {}).values()
    yield from actor.get("stash", ())


def matches(raw, pool, goods):
    from .knowledge import roster_key

    for item in pool:
        for alias in (item, goods.get(item, item)):
            key = roster_key(alias)
            if raw in (key, "the " + key, "a " + key, "an " + key):
                yield item
                break
