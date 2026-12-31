"""Shift pay, rent, debt and recipes in the campaign's inventory and clock."""

import re

from . import bank, career, daily, economy, employment, housing, school, workshop

BONUS_CAP = 50


def bonus_of(pay: int, stazh: int) -> int:
    return int(round(int(pay or 0) * min(BONUS_CAP, max(0, int(stazh))) / 100))


def admit_of(stazh: int) -> int:
    return 1 + max(0, int(stazh)) // 10


POSTS = (
    ("официант", "официантка", "будни 10-19", 1500, "кафе"),
    ("секретарь", "секретарша", "будни 9-18", 2200, "офис"),
    ("продавец", "продавщица", "будни 10-19", 1400, "магазин"),
    ("бариста", "бариста", "будни 8-16", 1300, "кофейня"),
)

RATE_DEFAULT = 3

INTEREST_CAP = 500

COLLECT_AT = 10000


ACTIONS = tuple(act for _, acts in daily.ECONOMY.values() for act in acts)


def check(value):
    if not value:
        raise ValueError("unavailable")


def view(s):
    return {k: s.get(k) for k in ("home", "job", "loan")} | {
        "recipes": s.get("recipes", {})
    }


def openings(s, labels=None):
    if s.get("openings"):
        return s["openings"]
    posts = {}
    for index, (key, _, hours, pay, site) in enumerate(POSTS):
        if labels:
            key = labels["job_titles"][index]
            site = labels["job_sites"][index]
            hours = labels["job_days"] + " " + hours.partition(" ")[2]
        posts[key] = {"hours": hours, "pay": economy.price(s, pay), "site": site, "needs": ""}
    return posts


def eligible(s, row):
    try:
        employment.schedule(row["hours"])
    except ValueError:
        return False
    if row["pay"] <= 0:
        return False
    if not row["needs"]:
        return True
    levels = {k.casefold(): v for k, v in s.get("scales", {}).items()}
    levels.update({k.casefold(): v for k, v in s.get("levels", {}).items()})
    for part in re.split("[,;，；]", row["needs"]):
        key = part.strip()
        if match := re.fullmatch(r"(.+?)\s+(\d{1,3})", key):
            if levels.get(match[1].casefold(), 0) < int(match[2]):
                return False
        elif not (levels.get(key.casefold(), 0) or s["bag"].get(key, 0)):
            return False
    return True


def duration(party, verb, arg):
    s = party.state
    if verb in ("recipe", "promote", "hidehome", "searchhome"):
        return 0
    if verb == "craft":
        row = s.get("recipes", {}).get(arg)
        check(row)
        return row["minutes"]
    if verb == "shift":
        minutes = employment.remaining(party, employment.selected(s, arg))
        check(minutes)
        return minutes
    if verb == "hire" and s.get("openings"):
        return 0
    return 60


def job_action(party, verb, arg, labels):
    s = party.state
    if verb == "promote":
        check(not arg)
        career.change(s, "promote")
        return career.rank(s["career"], labels)
    if verb == "hire":
        key = arg
        if not s.get("openings"):
            key = next((row[0] for row in POSTS if arg in row[:2]), arg)
        row = openings(s, labels).get(key) or openings(s).get(key)
        check(row and eligible(s, row))
        hours, pay, site = row["hours"], row["pay"], row["site"]
        employment.register(s, s, "работа", key, hours, pay, site)
        if s.get("openings"):
            del s["openings"][key]
        return f"{arg} · {site} · {hours} · {pay}"
    job = employment.selected(s, arg)
    if verb == "quit":
        employment.remove(s, job)
    else:
        job["manual_end"] = party.total()
    return job["name"]


def recipe_action(s, verb, arg, goods=None):
    if verb == "recipe":
        return workshop.register(s, arg, goods)
    return workshop.make(s, arg)


def perform(party, verb, arg, goods=None, *, lines=None):
    if verb in daily.ECONOMY["jobs"][1]:
        return job_action(party, verb, arg, lines and lines['finance'])
    if verb in daily.ECONOMY["housing"][1]:
        return housing.perform(party, verb, arg, goods, lines)
    if verb in daily.ECONOMY["crafting"][1]:
        return recipe_action(party.state, verb, arg, goods)
    amount, _, who = arg.partition("|")
    check(
        verb == "borrow"
        and amount.isdecimal()
        and 0 < int(amount) <= 10**7
        and len(who) <= 40
    )
    s = party.state
    check(not s.get("loan"))
    s["loan"] = {"creditor": who or "банк", "rate": RATE_DEFAULT, "day": party.day}
    s["debt"] = s.get("debt", 0) + int(amount)
    s["coins"] += int(amount)
    bank.entry(party, verb, int(amount))
    return f"{s['loan']['creditor']} · +{amount}"


def tick(party, old, labels, study_labels=None):
    state = party.state
    members = state.get("heroes", {})
    active = [sheet for sheet in (state, *members.values()) if not sheet.get("dead")]
    shared = state.get("shared_debt")
    notes = []
    for sheet in (state, *members.values()):
        if sheet.get("loan") and not sheet.get("debt"):
            del sheet["loan"]
    for current_day in range(old // 1440 + 1, party.day + 1):
        end = min(current_day * 1440, party.total())
        for sheet in active:
            prefix = sheet["name"] + " · " if members else ""
            # Work is paid first on ties. Never replay jobs from a paused school term.
            at = (
                school.stipend_at(party, sheet, end)
                if study_labels is not None
                else None
            )
            cut = max(old, at) if at is not None else end
            notes.extend(
                prefix + note
                for note in employment.settle(party, sheet, old, cut, labels)
            )
            if study_labels is not None:
                notes.extend(
                    prefix + note
                    for note in school.settle(party, sheet, old, end, study_labels)
                )
            if cut < end:
                notes.extend(
                    prefix + note
                    for note in employment.settle(party, sheet, cut, end, labels)
                )
        old = end
        if current_day == party.day:
            break
        # The party clock already points to the end of the move. Each completed
        # day settles at its own midnight, including during multi-day travel.
        day = current_day + 1
        for sheet in active:
            prefix = sheet["name"] + " · " if members else ""
            notes.extend(prefix + note for note in _settle(party, sheet, day, labels, at=end))
            if not shared:
                notes.extend(prefix + note for note in _interest(party, sheet, day, labels, at=end))
        # All rent shortfalls enter a shared balance before one daily interest charge.
        if shared:
            notes.extend(_interest(party, state, day, labels, at=end))
    return notes


def _settle(party, sheet, day, labels, *, at):
    home = sheet.get("home")
    gain = bank.savings(party, sheet, at=at)
    if gain:
        yield f"{labels['savings']} · +{gain}"
    rent = housing.payment(home) if home else 0
    if rent and not daily.enabled(party.state, "housing"):
        home["due"] += 1
    elif rent and day >= home["due"]:
        period = home.get("period", 7)
        cycles = 1 + (day - home["due"]) // period
        home["due"] += cycles * period
        bank.spend(party, rent * cycles, "rent", mandatory=True, sheet=sheet, at=at)
        yield f"{labels['rent']} · {rent * cycles}"


def _interest(party, sheet, day, labels, *, at):
    loan = sheet.get("loan")
    if loan and daily.enabled(party.state, "credit") and day > loan["day"]:
        if loan.get("bank") and not bank.available(party):
            return
        # The balance is already local, only the built-in ceiling needs conversion.
        cap = economy.price(party.state, INTEREST_CAP)
        interest = max(1, min(cap, sheet["debt"] * loan["rate"] // 100))
        sheet["debt"] += interest
        loan["day"] = day
        bank.entry(party, "interest", -interest, sheet=sheet, at=at)
        yield f"{labels['interest']} · {interest}"
        if sheet["debt"] >= economy.price(party.state, COLLECT_AT) and not loan.get("notice") and not loan.get("bank"):
            loan["notice"] = day
            yield f"{labels['notice']} · {loan['creditor']}"
