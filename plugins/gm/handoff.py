"""Move carried items between living heroes and nearby characters in one validated campaign turn."""

import re
from collections import Counter
from hashlib import blake2s

from . import inventory, npc_items

REQUEST = re.compile(
    r"(?:(?:give(?: to)?|hand to|передать|передаю|отдать|отдаю) +(.+?)|(.+?)に渡す|交给 *(.+?)) *[:：] *(.*)",
    re.I,
)


def _others(s):
    return [
        h
        for h in s.get("heroes", {}).values()
        if not h.get("dead") and h.get("hp", 0) > 0
    ] + npc_items.contacts(s)


def available(s):
    return bool(_others(s)) and any(s["bag"].values())


def _token(s, kind, name):
    key = (s.get("created_at"), s["turn"], s["name"], kind, name)
    return blake2s(repr(key).encode(), digest_size=10).hexdigest()


def token_for(s, h):
    return _token(s, "npc" if "contact" in h else "hero", h["name"])


def card(s, labels):
    return labels | {
        "recipients": [
            {"name": h["name"], "token": token_for(s, h)}
            for h in _others(s)
        ]
    }


def _unique(matches):
    if len(matches) != 1:
        raise ValueError("unknown or ambiguous choice")
    return matches[0]


def _recipient(s, token):
    return _unique([h for h in _others(s) if token == token_for(s, h)])


def command(s, token, items):
    _recipient(s, token)
    if not items or len(items) > 24:
        raise ValueError("invalid item list")
    for item, amount in Counter(items).items():
        if s["bag"].get(item, 0) < amount:
            raise ValueError("unavailable item")
    return " ".join(["handoff", token, *(_token(s, "item", i) for i in items)])


def _address(s, raw):
    target = raw.strip().casefold()
    if not target:
        raise ValueError("missing recipient")
    actors = [s, *s.get("heroes", {}).values(), *npc_items.contacts(s)]
    names = [
        (h, [
            str(value or "").casefold()
            for value in (h["name"], h.get("player"), *h.get("former_names", [h.get("aka")]))
        ])
        for h in actors
    ]
    exact = [h for h, aliases in names if target in aliases]
    if exact:
        return _unique(exact)
    endings = {"а": "е", "я": "е", "й": "ю", "ь": "ю", "ия": "ии"}

    def dative(alias):
        if not re.fullmatch("[а-яё]{2,}", alias):
            return False
        suffix = "ия" if alias.endswith("ия") else alias[-1]
        return target == alias[: -len(suffix)] + endings.get(suffix, suffix + "у")

    return _unique([h for h, aliases in names if any(dative(a) for a in aliases)])


def spoken(s, message, goods):
    found = REQUEST.fullmatch(message.strip())
    if not found or message.rstrip().endswith(("?", "？")):
        return ""
    try:
        recipient = _address(s, next(x for x in found.groups()[:3] if x))
        token = token_for(s, recipient)
        carried = [k for k, count in s["bag"].items() if count]

        def match(raw):
            return [
                k
                for k in carried
                if raw.strip().casefold() in (k.casefold(), goods.get(k, k).casefold())
            ]

        text = found[4].strip()
        whole = match(text)
        items = (
            [_unique(whole)]
            if whole
            else [_unique(match(i)) for i in re.split("[,;、，]", text)]
        )
        return command(s, token, items)
    except ValueError:
        return "handoff invalid"


def _condition(giver, receiver, item):
    if item in giver.get("dirty", ()):
        giver["dirty"].remove(item)
        receiver.setdefault("dirty", []).append(item)
    damage = giver.get("damage_by_item", {}).pop(item, None)
    if damage:
        receiver.setdefault("damage_by_item", {})[item] = damage


def perform(s, arg, lines):
    target, *requested = arg.split()
    receiver = _recipient(s, target)
    carried = {_token(s, "item", k): k for k, n in s["bag"].items() if n}
    if not requested or len(requested) > 24 or any(t not in carried for t in requested):
        raise ValueError("invalid choice")
    counts = Counter(carried[t] for t in requested)
    if "contact" in receiver:
        npc_items.give(s, s, receiver["contact"], counts)
        goods = lines["panel"]["goods"]
        return f"{s['name']} → {receiver['name']} · " + ", ".join(goods.get(i, i) for i in counts)
    bag = receiver["bag"].copy()
    for item, amount in counts.items():
        if amount > s["bag"][item]:
            raise ValueError("insufficient quantity")
        if s.get("things", {}).get(item, {}).get("slot"):
            if (
                amount != 1
                or s["bag"][item] != 1
                or bag.get(item)
                or any(
                    item in h.get("stash", ()) or item in h.get("gear", {}).values()
                    for h in (s, receiver)
                )
            ):
                raise ValueError("ambiguous garment condition")
        bag[item] = bag.get(item, 0) + amount
    inventory.capacity(s, {"bag": bag})
    receiver["bag"] = bag
    goods = lines["panel"]["goods"]
    receipt = []
    for item, amount in counts.items():
        inventory.consume(s, item, amount)
        if not s["bag"][item]:
            _condition(s, receiver, item)
        receipt.append(f"{goods.get(item, item)} × {amount}")
    return f"{s['name']} → {receiver['name']} · " + ", ".join(receipt)
