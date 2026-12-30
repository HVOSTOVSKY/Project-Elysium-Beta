"""Manage accounts, cards, cash and transfers within one campaign."""

from __future__ import annotations

from . import barter, currency, economy

COINS = ("фэнтези", "старина")

KEY = "банк"
SAVINGS_CAP = 200
LOAN_CAP = 10**7
BANK_RATE = 2
FAMILY = ("purse_in", "purse_out", "bank_to_purse", "purse_to_bank")
OPERATIONS = ("deposit", "withdraw", "repay", "bank_loan", *FAMILY)


def family(s):
    return not barter.active(s) and bool(
        s.get("heroes") or s.get("home") or "family_cash" in s
    )


def quoting(s):
    return not (currency.pending(s) and (s.get("pending_scene") or s.get("scene_retry")))


def allowed(party, verb):
    if verb not in OPERATIONS:
        return True
    s = party.state
    if barter.active(s) or not quoting(s):
        return False
    if verb in FAMILY and not family(s):
        return False
    if verb in ("deposit", "withdraw", "bank_to_purse", "purse_to_bank"):
        return available(party)
    return verb != "bank_loan" or eligible(party)


def available(party) -> bool:
    if barter.active(getattr(party, "state", {})) or "bank" in getattr(party, "state", {}).get("disabled", []):
        return False
    era = getattr(party, "era", None)
    return callable(era) and era() not in COINS


def state(party, name: str) -> dict:
    world = party.world() if hasattr(party, "world") else {}
    return dict(((world or {}).get(KEY) or {}).get(name) or {})


def _put(party, name: str, data: dict) -> None:
    world = party.world()
    every = dict(world.get(KEY) or {})
    every[name] = data
    world[KEY] = every
    party.set_world(world)


def balance(party, name: str) -> int:
    return int(state(party, name).get("счёт") or 0)


def open_account(
    party, name: str, amount: int = 0, card: str = "дебетовая", bank_name: str = ""
) -> None:
    data = state(party, name)
    data.update({"счёт": max(0, int(amount)), "карта": card})
    if bank_name:
        data["банк"] = bank_name[:40]
    _put(party, name, data)


def funds(party, hero) -> int:
    return int(getattr(hero, "money", 0) or 0) + drawable(party, hero.name)


def drawable(party, name):
    data = state(party, name) if available(party) else {}
    return int(data.get("счёт") or 0) if data.get("карта") else 0


def spendable(party, sheet):
    return sheet["coins"] + drawable(party, sheet["name"])


def charge(party, name: str, amount: int) -> int:
    if not available(party):
        return 0
    data = state(party, name)
    if not data.get("карта"):
        return 0
    taken = min(max(0, int(amount)), int(data.get("счёт") or 0))
    if taken:
        data["счёт"] = int(data["счёт"]) - taken
        _put(party, name, data)
    return taken


def deposit(party, name: str, amount: int) -> int:
    if not available(party):
        return 0
    amount = max(0, int(amount or 0))
    data = state(party, name)
    if not data:
        data = {"счёт": 0, "карта": "дебетовая"}
    data["счёт"] = int(data.get("счёт") or 0) + amount
    _put(party, name, data)
    return int(data["счёт"])


def withdraw(party, name: str, amount: int) -> int:
    return charge(party, name, amount)


def debt_owner(party, sheet):
    return party.state if party.state.get("shared_debt") else sheet


def entry(party, purpose, amount, *, sheet=None, at=None):
    s = party.state if sheet is None else sheet
    rows = s.setdefault("payments", [])
    rows.append(
        {
            "time": party.total() if at is None else at,
            "reason": purpose,
            "unit": party.state.get("economy", {}).get("unit", ""),
            "amount": amount,
            "cash": s["coins"],
            "account": balance(party, s["name"]),
            "debt": debt_owner(party, s).get("debt", 0),
        }
    )
    del rows[:-80]


def spend(party, amount, purpose, *, mandatory=False, sheet=None, at=None):
    s = party.state if sheet is None else sheet
    if (
        barter.active(party.state)
        or type(amount) is not int
        or amount <= 0
        or (not mandatory and spendable(party, s) < amount)
    ):
        raise ValueError("insufficient funds")
    cash = min(amount, s["coins"])
    s["coins"] -= cash
    due = amount - cash - charge(party, s["name"], amount - cash)
    if due and not mandatory:
        raise ValueError("insufficient funds")
    owner = debt_owner(party, s)
    owner["debt"] = owner.get("debt", 0) + due
    entry(party, purpose, -amount, sheet=s, at=at)
    return due


def transfer_family(party, verb, amount):
    s = party.state
    if amount > limits(party)[verb]:
        raise ValueError("insufficient funds")
    if verb == "purse_in":
        s["coins"] -= amount
    elif verb == "purse_out":
        s["coins"] += amount
    elif verb == "bank_to_purse":
        if withdraw(party, s["name"], amount) != amount:
            raise ValueError("card unavailable")
    elif verb == "purse_to_bank":
        deposit(party, s["name"], amount)
    delta = amount if verb in ("purse_in", "bank_to_purse") else -amount
    family_entry(party, s["name"], delta, verb)
    entry(party, verb, -delta)


def family_entry(party, hero, delta, reason):
    s = party.state
    s["family_cash"] = s.get("family_cash", 0) + delta
    rows = s.setdefault("family_transfers", [])
    rows.append({"hero": hero, "amount": delta, "reason": reason,
                 "unit": s.get("economy", {}).get("unit", ""), "time": party.total()})
    del rows[:-8]


def move(party, verb, amount):
    if not amount.isascii() or not amount.isdigit() or not 1 <= int(amount) <= 10**9:
        raise ValueError("invalid amount")
    amount = int(amount)
    s = party.state
    if not allowed(party, verb):
        raise ValueError("unavailable")
    if verb in FAMILY:
        transfer_family(party, verb, amount)
    elif verb == "bank_loan":
        if amount > LOAN_CAP:
            raise ValueError("loan unavailable")
        open_account(party, s["name"], balance(party, s["name"]) + amount, "кредитная")
        s["loan"] = {"creditor": "банк", "bank": True, "rate": BANK_RATE, "day": party.day}
        s["debt"] = amount
        entry(party, verb, amount)
    elif verb == "repay":
        if amount > s.get("debt", 0) or amount > funds(party, party.actor):
            raise ValueError("excess payment")
        s["debt"] -= amount
        spend(party, amount, verb)
        if not s["debt"]:
            s.pop("loan", None)
    elif available(party) and verb == "deposit" and s["coins"] >= amount:
        s["coins"] -= amount
        deposit(party, s["name"], amount)
        entry(party, verb, amount)
    elif (
        available(party) and verb == "withdraw" and balance(party, s["name"]) >= amount
    ):
        if withdraw(party, s["name"], amount) != amount:
            raise ValueError("card unavailable")
        s["coins"] += amount
        entry(party, verb, amount)
    else:
        raise ValueError("unavailable")
    return str(amount)


def eligible(party):
    s = party.state
    return (
        available(party) and "credit" not in s.get("disabled", ())
        and not s.get("debt") and not s.get("loan")
    )


def savings(party, sheet, *, at=None):
    if not available(party):
        return 0
    name = sheet["name"]
    amount = balance(party, name)
    if amount <= 0:
        return 0
    gain = min(economy.price(party.state, SAVINGS_CAP), max(1, amount // 200))
    deposit(party, name, gain)
    entry(party, "savings", gain, sheet=sheet, at=at)
    return gain


def limits(party):
    s = party.state
    if not quoting(s) or barter.active(s):
        return dict.fromkeys(OPERATIONS, 0)
    shared = min(s.get("family_cash", 0), 10**9)
    enabled = family(s)
    return {
        "purse_in": min(s["coins"], 10**9) if enabled else 0,
        "purse_out": shared if enabled else 0,
        "bank_to_purse": min(drawable(party, s["name"]), 10**9) if enabled else 0,
        "purse_to_bank": shared if enabled and available(party) else 0,
        "deposit": min(s["coins"], 10**9) if available(party) else 0,
        "withdraw": min(drawable(party, s["name"]), 10**9),
        "repay": min(s.get("debt", 0), funds(party, party.actor), 10**9),
        "bank_loan": LOAN_CAP if eligible(party) else 0,
    }


def command(party, data):
    operation, value = data.get("operation"), data.get("amount")
    if type(value) is int:
        value = str(value)
    if (
        operation not in OPERATIONS or not isinstance(value, str)
        or not 1 <= len(value) <= 10 or not value.isascii() or not value.isdecimal()
        or not 1 <= int(value) <= limits(party)[operation]
    ):
        raise ValueError("invalid transaction")
    return f"{operation} {int(value)}"


def card(party, lines):
    s = party.state
    labels = lines["finance"]
    live = available(party)
    if not live and not s.get("debt") and not family(s):
        return {}
    parts = [f"{labels['cash']} {s['coins']}"]
    if live:
        parts.append(f"{lines['panel']['account']} {balance(party, s['name'])}")
    if family(s):
        parts.append(f"{labels['family_cash']} {s.get('family_cash', 0)}")
    debt = labels["shared_debt"] if s.get("shared_debt") else lines["panel"]["debt"]
    parts.append(f"{debt} {s.get('debt', 0)}")
    actions = [
        {"key": op, "label": labels[op], "max": maximum, "hint": f"1–{maximum}"}
        for op, maximum in limits(party).items() if maximum and op in s["actions"]
    ]
    statement = []
    for row in reversed(s.get("payments", [])[-6:]):
        reason = row["reason"]
        caption = None
        if reason in (*OPERATIONS, "savings", "interest", "rent"):
            caption = labels[reason]
        elif reason in ("service", "sale"):
            caption = lines["scene_items"]["sold" if reason == "sale" else "service"]
        elif reason in ("dice", "cards", "lottery"):
            caption = lines["leisure"][reason]
        elif reason in ("work", "buy", "shift", "borrow"):
            caption = lines.get("move_" + reason)
        if not caption or "{" in caption:
            caption = labels["income" if row["amount"] > 0 else "expense"]
        delta = -row["amount"] if reason == "withdraw" else row["amount"]
        suffix = f" {row['unit']}" if row.get("unit") else ""
        statement.append(f"{caption} · {delta:+d}{suffix}")
    for row in reversed(s.get("family_transfers", [])):
        statement.append(
            f"{labels['family_cash']} · {row['hero']} · {row['amount']:+d} {row['unit']}".rstrip()
        )
    terms = []
    settings = s.get("economy", {})
    if currency.pending(s):
        terms.append(labels["provisional"].format(unit=settings["unit"]))
    elif settings.get("converted_from"):
        terms.append(labels["conversion"].format(old=settings["converted_from"], new=settings["unit"]))
    if live:
        terms.append(labels["savings_terms"].format(cap=economy.price(s, SAVINGS_CAP)))
    if any(op["key"] == "bank_loan" for op in actions):
        terms.append(labels["loan_terms"].format(cap=LOAN_CAP))
    elif s.get("loan"):
        terms.append(labels["rate"].format(rate=s["loan"]["rate"]))
    return {
        "title": labels["title"], "summary": economy.label(s, " · ".join(parts)),
        "terms": " ".join(terms), "operations": actions,
        "statement": statement, "history": labels["history"],
    }
