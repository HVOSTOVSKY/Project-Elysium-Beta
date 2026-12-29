"""Resolve tabletop games against one character's fictional cash and debit card."""

import hashlib
import json
import re

from . import bank, barter, dice, economy

GAMES = {"game", "игра", "ゲーム", "游戏"}
TICKETS = {"lottery", "ставка", "宝くじ", "彩票"}
RECORDS = GAMES | TICKETS
_NAMES = {
    "dice": ("dice", "кости", "кости против крупье", "サイコロ", "骰子"),
    "cards": ("cards", "карты", "カード", "纸牌", "扑克"),
}
_NUMBER = r"[0-9]+(?:[ \u00a0\u202f][0-9]{3})*"
_COIN = re.compile(
    rf"({_NUMBER})\s*(зол|сер|мед|мон|коп)[а-яё]*\.?(?:\s+монет[а-яё]*)?(?=\s|$)", re.I
)
_ALIASES = {
    "USD": r"долл(?:ар(?:а|ов)?)?|бакс(?:а|ов)?",
    "EUR": "евро",
    "GBP": "фунт(?:а|ов)?",
    "RUB": r"руб(?:ль|ля|лей)?|р",
    "JPY": "иен(?:а|ы)?|yen",
    "KRW": "вон(?:а|ы)?|won",
    "INR": "рупи(?:я|и|й)?",
    "UAH": "грив(?:на|ны|ен)",
    "TRY": "лир[аы]?",
    "THB": "бат(?:а|ов)?",
    "KZT": "тенге",
    "AED": "дирхам(?:а|ов)?",
    "CHF": "франк(?:а|ов)?",
    "MXN": "песо",
    "BRL": "реал(?:а|ов)?",
    "CR": "кредит(?:а|ов)?",
    "CNY": "юан(?:ь|я|ей)|元",
}


def _number(value):
    return int("".join(value.split()))


def _stake(s, value):
    from .table import require

    raw = value.strip().removeprefix("+").strip()
    require(0 < len(raw) <= 120)
    unit = s.get("economy", {}).get("unit", "")
    if unit == "Cu":
        if re.fullmatch(_NUMBER, raw):
            return _number(raw) * 100
        total = 0
        while raw:
            part = _COIN.match(raw)
            require(part)
            coin = part[2].casefold()
            factor = 10000 if coin == "зол" else 1 if coin in ("мед", "коп") else 100
            total += _number(part[1]) * factor
            raw = raw[part.end() :].strip()
        return total
    tokens = [unit, *(mark for mark, code in economy.SYMBOLS.items() if code == unit)]
    if unit == "CNY":
        tokens.append("¥")
    for token in tokens:
        if token and raw.casefold().startswith(token.casefold()):
            raw = raw[len(token) :].strip()
            break
        if token and raw.casefold().endswith(token.casefold()):
            raw = raw[: -len(token)].strip()
            break
    else:
        if unit in _ALIASES:
            raw = re.sub(rf"\s*(?:{_ALIASES[unit]})\.?$", "", raw, flags=re.I).strip()
    require(re.fullmatch(_NUMBER, raw))
    return _number(raw)


def record(party, key, raw, labels):
    from .table import name, person, require

    kind, _, who = key.partition(" ")
    hero = person(party.state, name(who, 40))
    if kind.casefold() in TICKETS:
        op = "lottery"
        value = re.sub(r"\s+на удачу$", "", raw, flags=re.I)
    else:
        game, sep, value = raw.partition("|")
        op = next(
            (k for k, names in _NAMES.items() if game.strip().casefold() in names), ""
        )
        require(sep and op)
    return settle(party, hero, op, _stake(party.state, value), labels)


def available(s, hero):
    return not (
        s.get("ended") or s.get("initiative") or hero.get("dead") or barter.active(s)
    ) and bank.quoting(s)


def settle(party, hero, op, bet, labels):
    from .table import require

    s = party.state
    require(available(s, hero) and op in ("dice", "cards", "lottery"))
    require(type(bet) is int and 0 < bet <= min(bank.spendable(party, hero), 10**9))
    unit = s.get("economy", {}).get("unit", "")
    if op == "lottery":
        bank.spend(party, bet, op, sheet=hero)
        mine = dice.roll("d20").total
        multiplier = 10 if mine == 20 else 2 if mine >= 15 else 0
        payout = multiplier * bet
        net = payout - bet
        score = str(mine)
    else:
        mine = dice.roll("d20").total
        dealer = dice.roll("d20").total
        bonus = 2 if op == "cards" else 0
        score = f"{mine} + 2 = {mine + bonus}" if bonus else str(mine)
        score += f" / {dealer}"
        net = bet if mine + bonus > dealer else -bet if mine + bonus < dealer else 0
        if net < 0:
            bank.spend(party, bet, op, sheet=hero)
        payout = max(0, net)
    if payout:
        hero["coins"] += payout
        bank.entry(party, op, payout, sheet=hero)
    if net == 9 * bet:
        result = "jackpot"
    elif net == 0:
        result = "draw"
    else:
        result = "win" if net > 0 else "loss"
    hero["last_game"] = (
        f"{hero['name']} · {labels[op]} ({bet}) · {score} · {labels[result]} {net:+d} {unit}".rstrip()
    )
    return hero["last_game"]


def card(s, hero, labels, revision):
    from .campaigns import Party

    if not hero.get("name") or s.get("awaiting_hero") or not available(s, hero):
        return {}
    funds = min(bank.spendable(Party(s), hero), 10**9)
    unit = s.get("economy", {}).get("unit", "")
    key = [s.get("created_at"), revision, hero["name"], unit, funds]
    return {
        "tag": hashlib.sha256(json.dumps(key).encode()).hexdigest()[:24],
        "available": funds,
        "unit": unit,
        "labels": labels,
        "games": ["dice", "cards", "lottery"],
        "last": hero.get("last_game", ""),
    }


def play(party, data, lines, revision):
    from .table import name, person, require

    hero = person(party.state, name(data.get("hero"), 40))
    book = card(party.state, hero, lines, revision)
    require(book and data.get("tag") == book["tag"])
    bet = data.get("amount")
    if isinstance(bet, str) and re.fullmatch("[0-9]{1,10}", bet):
        bet = int(bet)
    return settle(party, hero, data.get("operation"), bet, lines)
