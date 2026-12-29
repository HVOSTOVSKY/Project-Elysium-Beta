"""Campaign appraisals, sale receipts and service payments."""

import re

from . import bank, barter, inventory, payers

VALUATION = {"appraisal", "оценка", "оценить", "査定", "估价"}
SALE = {"sale", "продажа", "売却", "出售"}
SERVICE = {"service", "услуга", "サービス", "服务"}
_AUCTION = re.compile(
    r"нет|сброс|снять|[-—–]|начать|старт|выставить|осмотр|торг|молоток|продана|доставлена|договор|(?:ставка|покупатель|лот)(?: .*)?",
    re.I,
)
LIMIT = 60


def handles(key, value):
    verb = key.partition(" ")[0]
    return verb in SALE or ("|" in value and verb in VALUATION | SERVICE)


def normalize(item):
    return " ".join(item.casefold().split())


def quote(state, item):
    return state.get("appraisals", {}).get(normalize(item), 0)


def pay(party, actor, label, cost, labels, *, payer=None, place=""):
    state = party.state
    who = actor["name"] if payer is None else payer or labels["family"]
    if payer is None:
        bank.spend(party, cost, "service", sheet=actor)
    else:
        payers.charge(party, actor, payer, cost, label)
    unit = state.get("economy", {}).get("unit", "")
    return " · ".join(
        filter(None, (who, labels["service"], label, place, f"-{cost} {unit}".strip()))
    )


def record(party, heading, value, goods, labels):
    from . import scene_inventory
    from .table import name, person, require

    state = party.state
    require(not barter.active(state))
    verb, _, subject = heading.partition(" ")
    verb = verb.casefold()
    actor = person(state, name(subject)) if subject or verb not in VALUATION else state
    fields = [piece.strip() for piece in value.split("|")]
    item = name(fields[0])
    cost = None
    if len(fields) > 1:
        amount = re.fullmatch(scene_inventory._AMOUNT, fields[1], re.I)
        require(amount)
        cost = scene_inventory.amount(state, amount)
        require(cost)
    if verb in VALUATION:
        require(len(fields) == 2)
        key = normalize(inventory.resolve(state, item))
        prices = state.setdefault("appraisals", {})
        prices.pop(key, None)
        prices[key] = cost
        if len(prices) > LIMIT:
            del prices[next(iter(prices))]
        unit = state.get("economy", {}).get("unit", "")
        return f"{labels['appraisal']} · {item} · {cost} {unit}".strip()
    if verb in SERVICE:
        require(2 <= len(fields) <= 3)
        place = name(fields[2]) if len(fields) == 3 else ""
        return pay(party, actor, item, cost, labels, place=place)
    require(len(fields) <= 2 and (cost or not _AUCTION.fullmatch(item)))
    from .knowledge import roster_key

    candidates = set(inventory.matches(roster_key(item), inventory.owned(actor), goods))
    require(len(candidates) == 1)
    item = candidates.pop()
    return sell(party, actor, item, cost, goods, labels)


def sell(party, actor, item, cost, goods, labels):
    from .scene_inventory import _discard
    from .table import require

    state = party.state
    if cost is None:
        cost = quote(state, item)
    require(not barter.active(state) and cost and cost > 0)
    require(_discard(state, actor, item))
    actor["coins"] += cost
    bank.entry(party, "sale", cost, sheet=actor)
    unit = state.get("economy", {}).get("unit", "")
    return f"{actor['name']} · {labels['sold']} · {goods.get(item, item)} · +{cost} {unit}".strip()


def carried(state):
    if not state.get("appraisals") or barter.active(state) or not bank.quoting(state):
        return {}
    return {
        key: price
        for key, count in state["bag"].items()
        if count > 0
        and key not in state.get("gear", {}).values()
        and (price := quote(state, key))
    }


def perform(party, item, lines):
    from .table import require

    state = party.state
    cost = carried(state).get(item)
    require(cost)
    return sell(party, state, item, cost, lines["panel"]["goods"], lines["scene_items"])


_FEES = (
    ("stylist", 250, {"stylist", "стилиста", "スタイリスト", "造型师"}),
    ("hair removal", 400, {"hair removal", "эпиляцию", "脱毛", "脱毛护理"}),
    ("spa", 500, {"spa", "спа", "スパ", "水疗"}),
    ("manicure", 120, {"manicure", "маникюр", "ネイル", "美甲"}),
    ("salon", 200, {"salon", "салон", "サロン", "美容院"}),
)
_PAID = (
    re.compile(
        r"(.{1,80}?) (?:paid for (?:the |a )?|оплатил[аи]? |заплатил[аи]? за )(.+)",
        re.I,
    ),
    re.compile(r"(.{1,80}?)が(.+)の代金を払った"),
    re.compile(r"(.{1,80}?)支付了(.+?)(?:费用)?"),
)


def service(party, actor, line, people, seen, labels):
    for phrase in _PAID:
        if match := phrase.fullmatch(line):
            break
    else:
        return None
    name, label = match.groups()
    match_fee = next((row for row in _FEES if label.casefold() in row[2]), None)
    if not match_fee:
        return None
    kind, fee, _ = match_fee
    try:
        payer = payers.resolve(party.state, name, people)
    except ValueError:
        return None
    key = ("service", payer, kind)
    if not payer or key in seen:
        return None
    seen.add(key)
    if payers.funds(party.state, payer) < fee:
        return f"{payer} · {labels['funds']} · {label}"
    return pay(party, actor, label, fee, labels, payer=payer)
