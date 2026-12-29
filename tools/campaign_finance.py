"""Translate the classic GM ledger without inferring a budget from story prose."""

from plugins.gm import appraisals, bank, economy, housing, inventory, life, shop_stock
from plugins.gm.table import name, require


def denomination(s, world):
    raw = world.get("валюта", "")
    era = world.get("эпоха", "")
    require(isinstance(era, str) and isinstance(raw, str))
    require(not era or era in economy.BASE)
    require(type(world.get("валюта_задана", False)) is bool)
    if world.get("экономика") == "бартер" or raw == "бартер":
        require(raw in ("", "бартер"))
        s["era"] = era or "современность"
        s["economy"] = {"era": s["era"], "mode": "barter"}
        return
    if not raw and not era:
        return
    unit = economy.SYMBOLS.get(raw, raw)
    require(not unit or unit in economy.RATES or unit in ("Cu", "CR"))
    if not era:
        era = {"Cu": "старина", "CR": "будущее"}.get(unit, "современность")
    if era in economy.COIN:
        unit = "Cu"
    elif era == "будущее" and not world.get("валюта_задана"):
        unit = "CR"
    else:
        unit = unit or "USD"
        require(unit != "Cu")
    s["era"] = era
    economy.denominate(s, era, unit)
    for key in ("валюта_по_умолчанию", "валюта_переведена"):
        require(type(world.get(key, False)) is bool)
    if (
        era == "современность"
        and world.get("валюта_по_умолчанию")
        and not world.get("валюта_переведена")
        and not world.get("валюта_задана")
    ):
        s["economy"]["provisional"] = True


def number(record, key, default=0, low=0, high=10**9):
    value = record.get(key, default)
    require(type(value) is int and low <= value <= high)
    return value


def restore_wallets(s, world):
    """Only import the balances of contacts included in this campaign."""
    for key, field in (("кошельки", "wallet"), ("траты_на_меня", "spent")):
        rows = world.get(key, {})
        require(isinstance(rows, dict))
        for who, npc in s["npcs"].items():
            if who in rows:
                amount = number(rows, who, high=10**15 - 1)
                if s.get("economy", {}).get("mode") == "barter":
                    require(not amount)
                else:
                    npc[field] = amount


def restore_sales(s, world):
    if not s.get("stores") or s.get("economy", {}).get("mode") == "barter":
        return
    history = world.get("продано", {})
    require(isinstance(history, dict))
    today = s["hour"] // 24 + 1
    for key, store in s["stores"].items():
        rows = history.get(key, [])
        require(isinstance(rows, list))
        listed = {item.casefold() for item in store["prices"]}
        pending = {}
        for row in rows[-shop_stock.MAX_SALES:]:
            require(isinstance(row, dict))
            day = number(row, "день", -1, high=today)
            if today - day > shop_stock.HISTORY_DAYS:
                continue
            item = name(row.get("товар"))
            folded = item.casefold()
            pending.pop(folded, None)
            refilled = number(row, "пополнено", high=today)
            if refilled:
                require(refilled >= day)
                store["refilled_on"] = max(store.get("refilled_on", 0), refilled)
            elif folded not in listed:
                pending[folded] = (item, number(row, "цена", -1), day)
        for item, price, day in pending.values():
            store["prices"][item] = price
            shop_stock.sold(store, item, day)


def restore(s, world):
    denomination(s, world)
    restore_sales(s, world)
    accounts = world.get(bank.KEY, {})
    require(isinstance(accounts, dict))
    members = (s, *s["heroes"].values())
    for member in members:
        who = member["name"]
        if who in accounts:
            row = accounts[who]
            require(isinstance(row, dict))
            card = row.get("карта", "")
            require(card in ("", "дебетовая", "кредитная"))
            s["ledger"].setdefault(bank.KEY, {})[who] = {
                "счёт": number(row, "счёт"),
                "карта": card,
            }
    home = world.get("дом", {})
    if isinstance(home, dict) and "касса" in home:
        s["family_cash"] = number(home, "касса")
    debt = number(world, "долг")
    if s.get("economy", {}).get("mode") == "barter":
        if (
            debt
            or s.get("family_cash")
            or any(h["coins"] or housing.payment(h.get("home", {})) for h in members)
            or any(a["счёт"] for a in s["ledger"].get(bank.KEY, {}).values())
        ):
            raise ValueError("Barter conflicts with saved balances, debt or rent")
        return
    rows = world.get("цены", {})
    require(isinstance(rows, dict))
    held = {appraisals.normalize(key) for member in members for key in inventory.owned(member)}
    prices = {}
    for raw in rows:
        require(isinstance(raw, str))
        if appraisals.normalize(raw) in held:
            key = appraisals.normalize(name(raw))
            require(key not in prices and len(prices) < appraisals.LIMIT)
            prices[key] = number(rows, raw, low=1)
    if prices:
        s["appraisals"] = prices
    s["shared_debt"] = True
    s["debt"] = debt
    terms = world.get("долг_рост", {})
    require(isinstance(terms, dict))
    if not debt or not terms:
        return
    today = s["hour"] // 24 + 1
    creditor = name(terms.get("кредитор", "ростовщик"), 40)
    loan = {
        "creditor": creditor,
        "rate": number(terms, "ставка", life.RATE_DEFAULT, 1, 10),
        "day": number(terms, "день", today, 0, today),
    }
    if creditor == "банк":
        loan["bank"] = True
    if terms.get("коллекторы") is not None:
        loan["notice"] = number(terms, "коллекторы", 0, 0, today)
    s["loan"] = loan
