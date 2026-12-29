"""Stock-limited, local swaps and explicit exchanges recorded by the GM."""

import re

from . import inventory

SIGNAL = re.compile(
    r"\bбартер\w*|натуральн\w* обмен|вещь за вещь|обмен (?:вещ|товар)|"
    r"(?:мир|общество|экономика|деревня|племя) без денег|не пользуются деньгами|"
    r"\bbarter(?:ing)?\b|\b(?:world|society|economy|village) without money\b|"
    r"\bmoneyless (?:world|society|economy)\b|物々交換|貨幣のない世界|以物易物|没有货币|无货币社会",
    re.I,
)
NEGATION = re.compile(
    r"\b(?:без|не|никакого) бартер\w*|бартер\w* (?:нет|запрещ\w*|отмен\w*|не \w+)|"
    r"\b(?:no(?: more| longer)?|without|not|never|don't|doesn't) barter(?:ing)?\b|"
    r"\bbarter (?:is )?(?:forbidden|banned)\b|物々交換(?:は|を)?(?:しない|禁止)|"
    r"(?:不再|禁止|不允许|不用)以物易物",
    re.I,
)
MARKET = re.compile(
    r"\b(?:рынок|базар|ярмарка|market|marketplace|bazaar)\b|市場|集市|市场", re.I
)
KEYS = {"обмен", "barter", "exchange", "物々交換", "交换", "以物易物"}
MONEY_ACTIONS = frozenset(
    [
        "deposit",
        "withdraw",
        "repay",
        "bank_loan",
        "borrow",
        "rent",
        "shop",
        "purchase",
        "jobhunt",
        "hire",
        "shift",
        "promote",
        "quit",
        "work",
        "buy",
        "steal",
    ]
)


def setting(*fields):
    return any(SIGNAL.search(NEGATION.sub("", field)) for field in fields)


def active(s):
    return s.get("economy", {}).get("mode") == "barter"


def allows(s, verb):
    if not active(s):
        return verb != "exchange"
    return verb not in MONEY_ACTIONS


def begin(s, era):
    s["economy"] = {"era": era, "mode": "barter"}
    s["coins"] = 0
    if MARKET.search(s["location"]):
        for give, take in (("ration", "water"), ("bandage", "herb")):
            stock(s, give, take, 2)


def stock(s, give, take, count):
    rows = s.setdefault("trades", [])
    if give == take or not 1 <= count <= 99 or len(rows) >= 80:
        raise ValueError("invalid offer")
    if sum(row["place"] == s["location"] for row in rows) >= 8:
        raise ValueError("too many local offers")
    rows.append({"place": s["location"], "give": give, "take": take, "count": count})


def record(s, key, raw, goods):
    from .table import name, person, require

    aliases = {v.casefold(): k for k, v in (goods or {}).items()}

    def item(raw):
        label = name(raw)
        return aliases.get(label.casefold(), label)

    verb, _, hero = key.partition(" ")
    require(verb.casefold() in KEYS and active(s))
    if hero:
        actor = person(s, name(hero))
        parts = raw.replace("->", "→").split("→")
        require(len(parts) == 2 and not actor.get("dead"))
        swap(s, actor, item(parts[0]), item(parts[1]))
        return
    parts = [name(item) for item in raw.split("|")]
    require(len(parts) == 3 and parts[2].isascii() and parts[2].isdecimal())
    stock(s, item(parts[0]), item(parts[1]), int(parts[2]))


def swap(s, actor, give, take):
    if give == take:
        raise ValueError("same item")
    updated = {**actor, "bag": actor["bag"].copy()}
    inventory.consume(updated, give)
    inventory.give(s, updated, take)
    actor["bag"] = updated["bag"]
    if updated.get("device_lost"):
        actor["device_lost"] = True


def local(s):
    if not active(s) or s.get("pending_scene") or s.get("scene_retry"):
        return []
    return [
        row
        for row in s.get("trades", [])
        if row["place"] == s["location"] and row["count"] > 0
    ]


def available(s, row):
    try:
        swap(s, dict(s), row["give"], row["take"])
    except ValueError:
        return False
    return True


def tag(s):
    return f"exchange-{s['created_at']}-{s['turn']}-{s['name']}"


def caption(row, goods):
    a, b = row["give"], row["take"]
    return f"{goods.get(a, a)} → {goods.get(b, b)}"


def offers(s, labels):
    rows = local(s)
    if "exchange" not in s["actions"] or not rows:
        return {}
    return {
        "choice_card": {
            "kind": "barter",
            "вопрос": labels["barter"],
            "герой": s["name"],
            "tag": tag(s),
            "варианты": [
                {
                    "label": caption(row, labels["goods"])
                    + " · "
                    + labels["barter_stock"].format(count=row["count"]),
                    "available": available(s, row),
                }
                for row in rows
            ],
        }
    }


def command(s, data):
    rows = local(s)
    i = data.get("index")
    if (
        data.get("tag") != tag(s)
        or data.get("hero") != s["name"]
        or type(i) is not int
        or not 0 <= i < len(rows)
        or not available(s, rows[i])
    ):
        raise ValueError("stale or unavailable offer")
    return f"exchange {i}"


def perform(s, arg, goods):
    rows = local(s)
    if not arg.isascii() or not arg.isdecimal() or int(arg) >= len(rows):
        raise ValueError("unknown exchange")
    row = rows[int(arg)]
    swap(s, s, row["give"], row["take"])
    row["count"] -= 1
    if not row["count"]:
        s["trades"].remove(row)
    return caption(row, goods)
