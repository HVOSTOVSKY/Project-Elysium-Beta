"""Resolve explicit changes to a hero's belongings in a confirmed scene."""

import re
from copy import deepcopy

from . import appraisals, bank, barter, inventory, market, payers, shop_stock, wardrobe
from .knowledge import roster_key
from .mailbox import DEVICE

_LOSS = (
    r"(?:ты|вы) (?:выбросил[аи]?|выкинул[аи]?|потерял[аи]?|утратил[аи]?|выбрасываешь|теряешь) (.+)",
    r"у (?:тебя|вас) (?:украли|изъяли|отобрали|конфисковали|забрали|похитили) (.+)",
    r"(?:ты|вы) оставил[аи]? (.+?) (?:в такси|в поезде|в автобусе|на вокзале)",
    r"(?:твой|твои|твоя|твое) (.+) (?:исчез|пропал|украден|похищен)(?:а|о|и|ы)?",
    r"you (?:lost|discarded|threw away|dropped|misplaced) (?:your )?(.+)",
    r"your (.+) (?:was stolen|was confiscated|went missing|disappeared)",
    r"(?:someone|a thief) stole (?:your )?(.+)",
    r"あなた[はが](.+)を(?:捨てた|なくした|失った|盗まれた|没収された)",
    r"あなたの(.+)が(?:盗まれた|なくなった|没収された)",
    r"你(?:丢掉了|丢失了|遗失了|扔掉了|丢了)(.+)",
    r"你的(.+)(?:被偷了|丢了|被没收了|不见了)",
)
_REMOVE = (
    r"(?:ты|вы) (?:снял[аи]?|снимаешь|стянул[аи]?|сбросил[аи]?) (?:с себя )?(.+)",
    r"с (?:тебя|вас) (?:сорвали|сняли|стянули) (.+)",
    r"you (?:took off|removed) (?:your )?(.+)",
    r"あなた[はが](.+)を(?:脱いだ|外した)",
    r"你(?:脱下了|摘下了|取下了)(.+)",
)


_STORAGE = (
    r"из (?:хранилища|сейфа|кладовой) (?:украли|пропал[аои]?|изъяли) (.+)",
    r"(?:someone|a thief) stole (.+) from storage",
    r"倉庫から(.+)が盗まれた",
    r"仓库里的(.+)被偷了",
)


def _match(line, actor, goods):
    keys = set(inventory.owned(actor))
    candidates = set()
    for verb, patterns in (("lost", _LOSS), ("removed", _REMOVE)):
        for pattern in patterns:
            if match := re.fullmatch(pattern, line):
                for item in inventory.matches(match[1], keys, goods):
                    candidates.add((verb, item))
    return candidates.pop() if len(candidates) == 1 else None


def _discard(state, actor, item):
    worn = actor.get("gear", {})
    if item in worn.values():
        if inventory.held(actor, item) != 1 or wardrobe.locked(state, item):
            return False
        slot = next(key for key, value in worn.items() if value == item)
        del worn[slot]
        if item in actor.get("from_closet", ()):
            actor["from_closet"].remove(item)
    elif actor["bag"].get(item):
        inventory.consume(actor, item)
    elif item in actor.get("stash", ()):
        actor["stash"].remove(item)
    else:
        return False
    if DEVICE.search(item):
        actor["device_lost"] = True
    if not inventory.held(actor, item):
        actor.get("damage_by_item", {}).pop(item, None)
        if item in actor.get("dirty", ()):
            actor["dirty"].remove(item)
    return True


def _remove(state, actor, item):
    if item not in actor.get("gear", {}).values():
        return False
    fields = ("gear", "bag", "stash", "from_closet")
    updated = {k: deepcopy(actor[k]) for k in fields if k in actor}
    try:
        inventory.equip(state, updated, item, remove=True)
    except ValueError:
        return False
    actor.update(updated)
    return True


def _protected(party, actor, item):
    stamp = actor.get("purchases", {}).get(item)
    return stamp is not None and 0 <= party.total() - stamp <= market.PURCHASE_GRACE


def resolve(state, actor, line, goods, labels, seen, people, following):
    from .campaigns import Party

    party = Party(state)
    room = state.get("storage", {}).get(state["location"], {})
    for pattern in _STORAGE:
        if match := re.fullmatch(pattern, roster_key(line)):
            candidates = set(inventory.matches(match[1], room, goods))
            if len(candidates) != 1:
                return None
            item = candidates.pop()
            if item in seen or room[item] <= 0:
                return None
            if any(
                _protected(party, hero, item)
                for hero in (state, *state.get("heroes", {}).values())
            ):
                return None
            room[item] -= 1
            if not room[item]:
                del room[item]
            seen.add(item)
            return f"{state['location']} · {labels['lost']} · {goods.get(item, item)}"
    if not barter.active(state):
        if receipt := appraisals.service(party, actor, line, people, seen, labels):
            return receipt
        purchase, raw_payer = payers.identify(line)
        for pattern in _TRADE:
            if match := pattern.fullmatch(purchase):
                sell = match["verb"].casefold() in _SALES
                if not sell and raw_payer is None:
                    raw_payer = payers.after(following, match["item"])
                try:
                    payer = payers.resolve(state, raw_payer, people)
                except ValueError:
                    return f"{actor['name']} · {labels['unknown_payer']}"
                return trade(
                    party,
                    actor,
                    match["item"],
                    match,
                    goods,
                    labels,
                    seen,
                    payer=payer,
                    sell=sell,
                )
    parsed = _match(roster_key(line), actor, goods)
    if not parsed:
        return None
    action, item = parsed
    if item in seen:
        return None
    if action == "lost" and _protected(party, actor, item):
        seen.add(item)
        return f"{actor['name']} · {labels['kept']} · {goods.get(item, item)}"
    change = _discard if action == "lost" else _remove
    if not change(state, actor, item):
        return None
    seen.add(item)
    return f"{actor['name']} · {labels[action]} · {goods.get(item, item)}"


_AMOUNT = r"(?P<price>[0-9]{1,10}|[0-9]{1,3}(?: [0-9]{3}){1,3})(?: ?(?P<unit>[a-z]{3}|рублей|рубля|рубль|₽|dollars?|円|元|coins?|монет[аы]?))?"
_TRADE = tuple(
    re.compile(pattern, re.I)
    for pattern in (
        rf"(?:ты|вы) (?P<verb>купил[аи]?|продал[аи]?) (?P<item>.+?)(?: за {_AMOUNT})?",
        rf"you (?P<verb>bought|purchased|sold) (?P<item>.+?)(?: for {_AMOUNT})?",
        rf"あなた[はが](?P<item>.+?)を(?:{_AMOUNT}で)?(?P<verb>買った|売った)",
        rf"你(?:(?:花了|以){_AMOUNT})?(?P<verb>买了|买下了|卖掉了|卖了)(?P<item>.+)",
    )
)
_SALES = {"продал", "продала", "продали", "sold", "売った", "卖掉了", "卖了"}
_UNITS = {
    **dict.fromkeys(("руб", "рублей", "рубля", "рубль", "₽"), "RUB"),
    "dollar": "USD",
    "dollars": "USD",
    "円": "JPY",
    "元": "CNY",
    **dict.fromkeys(("coin", "coins", "монета", "монеты", "монет"), "Cu"),
}


def _quote(party, raw, goods, offered, shop_name):
    from .table import name

    state = party.state
    shops = market.nearby(party)
    if shop_name:
        if shop_name not in shops:
            return raw, 0, "closed", None
        shops = {shop_name: shops[shop_name]}
    offers = []
    missing = []
    closed = set()
    opened = []
    for key in shops or [state["location"]]:
        prices = market.prices(party, key)
        if prices is None:
            closed.update(
                inventory.matches(
                    roster_key(raw), shops.get(key, {}).get("prices", {}), goods
                )
            )
            continue
        opened.append(key)
        for item in inventory.matches(roster_key(raw), prices, goods):
            offers.append((item, prices[item], key))
        for item in inventory.matches(roster_key(raw), shops.get(key, {}).get("sold", {}), goods):
            missing.append((item, key))
    if len(offers) > 1 and state.get("shop") in opened:
        offers = [offer for offer in offers if offer[2] == state["shop"]] or offers
    if len(offers) == 1:
        item, cost, key = offers[0]
        return item, cost, "" if cost else "unpriced", key if shops else None
    if not offers and missing:
        if len(missing) != 1:
            return raw, 0, "unpriced", None
        item, key = missing[0]
        info = state.get("things", {}).get(item, {})
        # A new priced receipt for a consumable represents another unit off the shelf.
        if offered and inventory.usable(inventory.category(item, info), info):
            return item, shop_stock.quote(state, shops[key]["prices"][item]), "", key
        return item, 0, "sold_out", None
    if not offers and (closed or (shops and not opened)):
        return raw, 0, "closed", None
    if not offers and offered and (not state.get("stores") or len(opened) == 1):
        try:
            key = name(re.sub(r"^(?:an?|the) ", "", raw, flags=re.I))
            if not re.fullmatch(r"[\w][\w ’'-]*", key) or re.search(
                r"\b(?:and|or|for|with|или|вместе|за|и)\b|以及|或者|または", key, re.I
            ):
                raise ValueError
            item = inventory.resolve(state, key)
        except ValueError:
            return raw, 0, "unpriced", None
        return item, offered, "", opened[0] if shops else None
    return raw, 0, "unpriced", None


def amount(state, found):
    unit = state.get("economy", {}).get("unit", "")
    quoted = (found["unit"] or "").casefold()
    if quoted and _UNITS.get(quoted, quoted.upper()).casefold() != unit.casefold():
        return None
    offered = int((found["price"] or "0").replace(" ", ""))
    return offered if offered <= 10**9 else None


def trade(
    party,
    actor,
    raw,
    found,
    goods,
    labels,
    seen,
    *,
    payer=None,
    sell=False,
    shop_name=None,
    prepaid=False,
):
    state = party.state
    unit = state.get("economy", {}).get("unit", "")
    offered = amount(state, found)
    if offered is None:
        return None
    shop = None
    if sell:
        candidates = set(
            inventory.matches(roster_key(raw), inventory.owned(actor), goods)
        )
        if len(candidates) != 1:
            return None
        item = candidates.pop()
        cost = offered if found["price"] is not None else appraisals.quote(state, item)
        reason = "" if cost else "unpriced"
    elif prepaid and not shop_name:
        item, cost, reason = inventory.resolve(state, raw), 0, ""
    else:
        item, cost, reason, shop = _quote(party, raw, goods, offered, shop_name)
        if prepaid:
            cost = 0
    if item in seen:
        return None
    seen.add(item)
    delta = ""
    if not sell and reason in ("", "sold_out") and market.already_owned(state, actor, item):
        return f"{actor['name']} · {labels['owned']} · {goods.get(item, item)}"
    if not reason and sell:
        try:
            return appraisals.sell(party, actor, item, cost, goods, labels)
        except ValueError:
            return None
    elif not reason:
        funds = (
            bank.spendable(party, actor)
            if payer is None
            else payers.funds(state, payer)
        )
        if funds < cost:
            reason = "funds"
        else:
            try:
                market.checkout(party, actor, item, cost, payer=payer, shop=shop, base=offered)
            except ValueError:
                reason = "full"
            else:
                reason = "prepaid" if prepaid else "bought"
                if cost:
                    delta = f" · -{cost} {unit}"
    if payer is not None and not sell:
        delta = f" · {labels['payer']} · {payer or labels['family']}{delta}"
    return (
        f"{actor['name']} · {labels[reason]} · {goods.get(item, item)}{delta}".rstrip()
    )
