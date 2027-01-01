"""Per-character clothing, location-aware storage and named outfits."""

import re

from ely.core.game_actions import outfit_title_taken, wardrobe_operations, wardrobe_request

from . import inventory, wear
from .table import name, require

LIMIT = 12
ITEMS = 14
TYPES = {
    "обувь": r"ботин|туфл|кроссов|кед[ыа]|сапог|\b(?:shoes?|boots?|sneakers?)\b|靴|鞋",
    "верхняя": r"куртк|пальто|плащ|\b(?:jacket|cloak|raincoat|coat(?! of arms))\b|パーカー|コート|外套",
    "низ": r"брюк|юбк|джинс|шорт|\b(?:pants|trousers|skirt|jeans|shorts)\b|ズボン|スカート|裤|裙子",
    "платье": r"плать|\b(?:dress|sundress)\b|ワンピース|连衣裙",
    "верх": r"рубаш|блуз|футбол|свитер|топ\b|\b(?:shirt|sweater|blouse)\b|シャツ|衬衫|上衣",
    "ночное": r"пижам|p[ay]jamas|パジャマ|睡衣",
    "костюм": r"костюм|\b(?:uniform|suit)\b|制服",
    "аксессуар": r"шарф|шапк|галстук|\b(?:scarf|hat)\b|帽",
    "украшение": r"кольцо|кулон|серьг|\b(?:pendant|ring)\b|ネックレス|项链",
}
PROTECTED = {
    "neck",
    "finger",
    "ring",
    "ear",
    "jewelry",
    "украшение",
    "оковы",
    "weapon",
    "hand",
    "оружие",
}
STYLES = {
    "work": r"офис|делов|рабоч|форменн|униформ|business|office|uniform|仕事|制服|正装",
    "sport": r"спорт|кроссов|sport|gym|running|sneakers|トレーニング|スポーツ|运动",
    "home": r"домаш|пижам|тапоч|халат|home|slippers|p[ay]jamas|部屋着|パジャマ|睡衣|居家",
}
HOME = re.compile(
    r"^(дом|квартира|home|house|apartment|自宅|家|住处)(?:$|[ ·:/])", re.I
)
CLOSET = re.compile(
    r"гардероб|примерочн|wardrobe|fitting room|closet|更衣室|衣柜|試着室|クローゼット",
    re.I,
)


def near(s):
    from .housing import another_home, contains

    here = s.get("location", "")
    if another_home(s, here):
        return False

    def room(place):
        return HOME.search(place) or CLOSET.search(
            place + " " + s.get("map", {}).get(place, {}).get("about", "")
        )

    if (
        not here
        or room(here)
        or any(x["place"] == here for x in s.get("stores", {}).values())
    ):
        return True
    home = s.get("home")
    if home:
        return contains(home, here) or (not home.get("floor") and here in home["rooms"])
    return not any(room(p) for p in (*s.get("places", ()), *s.get("map", {})))


def stock(s, h, lines):
    """Equip a newly assembled character without changing existing saves."""
    if h.get("gear") or h.get("stash") or h.get("outfits"):
        return
    data = lines["clothing"]
    catalog = s.setdefault("wardrobe_catalog", {})
    groups = {}
    for category, season, item in data["items"]:
        catalog[item] = {"slot": category, "season": season}
        groups.setdefault(category, []).append(item)

    def casual(i, j, k):
        return [groups["верх"][i], groups["низ"][j], groups["обувь"][k]]

    outfits = {
        lines["wardrobe"]["daily"]: casual(0, 0, 0),
        lines["wardrobe"]["work"]: [*casual(2, 1, 1), groups["верхняя"][1]],
        lines["wardrobe"]["sport"]: [*casual(3, 2, 2), groups["верхняя"][2]],
        lines["wardrobe"]["home"]: casual(4, 3, 3),
        data["evening"]: [groups["платье"][0], groups["обувь"][1]],
        data["night"]: [groups["ночное"][0]],
    }
    worn = outfits[lines["wardrobe"]["daily"]]
    h["gear"] = {catalog[item]["slot"]: item for item in worn}
    h["from_closet"] = list(worn)
    h["outfits"] = outfits
    h["stash"] = [item for _, _, item in data["items"] if item not in worn]
    for item in worn:
        register(s, item)


def slot(s, item):
    explicit = s.get("things", {}).get(item, {}).get("slot") or s.get(
        "wardrobe_catalog", {}
    ).get(item, {}).get("slot")
    if explicit:
        return explicit
    return next(
        (key for key, rx in TYPES.items() if re.search(rx, item, re.I)), "прочее"
    )


def register(s, item):
    things = s.setdefault("things", {})
    if item not in things:
        things[item] = {
            "slot": slot(s, item),
            "about": "",
            "effects": {},
            "cursed": False,
            "removable": True,
            "kind": "",
        }
    require(things[item].get("slot"))


def carried(s, h):
    return [
        k
        for k, n in h["bag"].items()
        if n and s.get("things", {}).get(k, {}).get("slot")
    ]


def locked(s, item):
    row = s.get("things", {}).get(item, {})
    return row.get("cursed") or not row.get("removable", True)


def clothes(s, h):
    return [
        v
        for k, v in h.get("gear", {}).items()
        if k.casefold() not in PROTECTED and not locked(s, v)
    ]


ONE_PIECE = {
    "платье",
    "костюм",
    "комплект",
    "ночное",
    "купальник",
    "dress",
    "suit",
    "onesie",
}
SEPARATES = {"верх", "низ", "body", "top", "bottom", "legs"}


def conflicts(category, others):
    if category in ONE_PIECE:
        return not (ONE_PIECE | SEPARATES).isdisjoint(others)
    return category in SEPARATES and not ONE_PIECE.isdisjoint(others)


def laundry(s, h):
    if not near(s):
        return []
    items = dict.fromkeys([*h.get("gear", {}).values(), *carried(s, h), *h.get("stash", ())])
    return [item for item in items if washable(h, item)]


def washable(h, item):
    damage = h.get("damage_by_item", {}).get(item, {})
    return bool(item in h.get("dirty", ()) or damage.get("creased") or damage.get("wet_until"))


def launder(s, h, item):
    require(item in laundry(s, h))
    if item in h.get("dirty", ()):
        h["dirty"].remove(item)
    damage = h.get("damage_by_item", {}).get(item)
    if damage:
        damage.pop("creased", None)
        damage.pop("wet_until", None)
        if "wear" in damage:
            damage["wear"] = max(0, damage["wear"] - 15)
        if not damage:
            del h["damage_by_item"][item]


def view(s, h, labels):
    weather = s.get("simulation", {}).get("season", "")

    def row(item):
        from . import seasonal

        season = seasonal.tier(s, item)
        warning = seasonal.warning(s, item, weather)
        return {
            **s.get("things", {}).get(item, {}),
            "name": item,
            "season": season,
            "warning": " · ".join(filter(None, (
                labels.get(warning, ""),
                wear.condition(h.get("damage_by_item", {}).get(item, {}), labels["condition"]),
            ))),
            "wear": h.get("damage_by_item", {}).get(item, {}).get("wear", 0),
            "slot": slot(s, item),
            "locked": bool(locked(s, item)),
            "dirty": washable(h, item),
        }

    worn = [row(i) for i in h.get("gear", {}).values()]
    bag = [row(i) for i in carried(s, h)]
    stash = [row(i) for i in dict.fromkeys(h.get("stash", ()))]
    outfit = set(clothes(s, h))
    looks = h.get("outfits", {})
    now = next((k for k, v in looks.items() if set(v) == outfit), "")
    accessible = near(s)
    pool = [*bag, *worn, *(stash if accessible else [])]
    owned = {row["name"] for row in pool}
    fixed = {row["slot"] for row in worn if row["locked"]}

    def available(items):
        return set(items) <= owned and not any(
            slot(s, i) in fixed or conflicts(slot(s, i), fixed) for i in items
        )

    return {
        "operations": list(wardrobe_operations()),
        "near": accessible,
        "can_save": bool(outfit),
        "can_seed": not looks
        and any(
            not x["locked"] and x["slot"].casefold() not in PROTECTED for x in pool
        ),
        "worn": worn,
        "stash": stash,
        "carried": bag,
        "closet": bag,
        "labels": labels,
        "looks": {
            "current": now,
            "items": [
                {"name": k, "items": v, "available": available(v)}
                for k, v in looks.items()
            ],
        },
    }


def transfer(s, h, item, pack):
    require(near(s))
    storage = h.setdefault("stash", [])
    register(s, item)
    if pack:
        storage.remove(item)
        inventory.give(s, h, item)
    else:
        require(len(storage) < inventory.WARDROBE_CAP and h["bag"].get(item, 0) > 0)
        h["bag"][item] -= 1
        storage.append(item)


def change(s, h, desired, *, whole=False, remove=""):
    gear = h.setdefault("gear", {})
    storage = h.setdefault("stash", [])
    borrowed = h.setdefault("from_closet", [])
    if remove:
        require(gear.get(slot(s, remove)) == remove)
    wanted = {slot(s, v): v for v in desired}
    require(len(wanted) == len(desired))
    require(not any(conflicts(k, wanted.keys() - {k}) for k in wanted))
    outgoing = [
        (k, v)
        for k, v in gear.items()
        if wanted.get(k) != v
        and (
            v == remove
            or k in wanted
            or conflicts(k, wanted)
            or whole
            and v in clothes(s, h)
        )
    ]
    require(not any(locked(s, v) for _, v in outgoing))
    accessible = near(s)
    for k, item in wanted.items():
        if gear.get(k) == item:
            continue
        if h["bag"].get(item, 0):
            h["bag"][item] -= 1
        else:
            require(accessible and item in storage)
            register(s, item)
            storage.remove(item)
            borrowed.append(item)
    for k, item in outgoing:
        del gear[k]
        if item in borrowed:
            borrowed.remove(item)
            if accessible and len(storage) < inventory.WARDROBE_CAP:
                storage.append(item)
                continue
        h["bag"][item] = h["bag"].get(item, 0) + 1
    gear.update(wanted)
    inventory.capacity(s, h)


def save(h, title, items):
    pool = h.setdefault("outfits", {})
    require(0 < len(items) <= ITEMS)
    key = next((k for k in pool if k.casefold() == title.casefold()), title)
    same = next((k for k, v in pool.items() if set(v) == set(items)), None)
    if same:
        return same
    require(key in pool or len(pool) < LIMIT)
    pool[key] = items
    return key


def seed(s, h, t):
    require(not h.get("outfits"))
    available = [
        *(h.get("stash", ()) if near(s) else []),
        *carried(s, h),
        *clothes(s, h),
    ]
    options = [
        v
        for v in dict.fromkeys(available)
        if slot(s, v).casefold() not in PROTECTED and not locked(s, v)
    ]
    require(options)
    matches = {
        i: next(
            (style for style, rx in STYLES.items() if re.search(rx, i, re.I)), "daily"
        )
        for i in options
    }
    for style in ("daily", *STYLES):
        if style != "daily" and style not in matches.values():
            continue
        outfit = {}
        for item in sorted(options, key=lambda i: matches[i] != style):
            if (
                matches[item] in {style, "daily"}
                or style == "daily"
                and "daily" not in matches.values()
            ):
                category = slot(s, item)
                if not conflicts(category, outfit):
                    outfit.setdefault(category, item)
        if outfit:
            save(h, t[style], list(outfit.values())[:ITEMS])
    return ", ".join(h["outfits"])


def apply(s, h, op, value, t):
    require(
        not s.get("initiative")
        and not h.get("dead")
        and h["hp"] > 0
        and not s.get("awaiting_hero")
    )
    op, value = wardrobe_request(op, value, wardrobe_operations())
    if op == "seed":
        return seed(s, h, t)
    key = name(value, 40 if op in {"save", "wear", "delete"} else 80)
    if op == "save":
        require(not outfit_title_taken(key, h.get("outfits", {})))
        key = save(h, key, clothes(s, h))
    elif op in {"wear", "delete"}:
        require(key in h.get("outfits", {}))
        if op == "delete":
            del h["outfits"][key]
        else:
            change(s, h, h["outfits"][key], whole=True)
    elif op in {"pack", "store"}:
        transfer(s, h, key, op == "pack")
    else:
        raise ValueError("unknown wardrobe action")
    return t[op] + " · " + key


def spoken(s, message):
    looks = s.get("outfits", {})
    if not looks:
        return None
    text = message.strip().rstrip("!.。！").strip()
    m = re.fullmatch(
        r'(?:(?:я )?(?:переодеваюсь|одеваюсь|надеваю|надеть|переодеться)(?: в)?(?: образ)?|(?:i )?(?:wear|put on|change into)(?: outfit)?|换上|穿上)\s*[«"「]?([^»"」?？]+?)[»"」]?(?:を着る)?',
        text,
        re.I,
    )
    if not m:
        m = re.fullmatch(r"「?([^」?？]+?)」?を着る", text)
    if not m:
        return None
    phrase = m[1].casefold().strip()
    aliases = {
        "на работу": "рабочая",
        "домашнее": "домашняя",
        "на тренировку": "спортивная",
        "повседневное": "повседневная",
    }
    return next(
        (k for k in looks if k.casefold() in {phrase, aliases.get(phrase)}), None
    )
