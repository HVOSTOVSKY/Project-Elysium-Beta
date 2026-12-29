"""Server-side goods, prices and single-use choices tied to a committed turn."""

from hashlib import sha256

from . import (
    alarms,
    bank,
    barter,
    career,
    commute,
    daily,
    economy,
    employment,
    hours,
    inventory,
    life,
    shift_play,
    shop_stock,
)

PURCHASE_GRACE = 24 * 60
PRICES = {
    "ration": 3,
    "bandage": 5,
    "water": 1,
    "cloth": 2,
    "wire": 4,
    "wood": 3,
    "herb": 4,
}


def nearby(party):
    s = party.state
    return {
        key: row
        for key, row in s.get("stores", {}).items()
        if row["place"] == s["location"]
    }


def prices(party, key):
    s = party.state
    if barter.active(s):
        return None
    if not s.get("stores"):
        if key == s["location"]:
            return {
                item: shop_stock.quote(s, economy.price(s, cost))
                for item, cost in PRICES.items()
            }
        return None
    row = nearby(party).get(key)
    if row:
        schedule = hours.parse(row["hours"])
        if schedule and hours.remaining(party, *schedule):
            return {
                item: shop_stock.quote(s, cost)
                for item, cost in shop_stock.available(row).items()
            }
    return None


def brief(party):
    state = party.state
    if barter.active(state):
        return {}
    stores = nearby(party)
    keys = list(stores) if state.get("stores") else [state["location"]]
    if state.get("shop") in keys:
        keys.remove(state["shop"])
        keys.insert(0, state["shop"])
    shelves = {}
    for key in keys[:4]:
        quote = prices(party, key)
        shelves[key] = dict(list(quote.items())[:10]) if quote is not None else "closed"
    from . import appraisals, npc_items

    context = {"spendable": bank.spendable(party, state), "shelves": shelves}

    valuations = {item: cost for item in inventory.owned(state) if (cost := appraisals.quote(state, item))}
    if valuations:
        context["appraisals"] = dict(list(valuations.items())[:10])
    if bank.family(state):
        context["family_fund"] = state.get("family_cash", 0)
    wallets = {
        row["name"]: row["contact"]["wallet"] for row in npc_items.contacts(state)
        if "wallet" in row["contact"]
    }
    if wallets:
        context["wallets"] = dict(list(wallets.items())[:8])
    return {"market": context}


def storage(s, verb, item):
    room = s.setdefault("storage", {}).setdefault(s["location"], {})
    if not item or len(item) > 80:
        raise ValueError("missing item")
    if verb == "store" and s["bag"].get(item, 0):
        inventory.drop(s, item)
        room[item] = room.get(item, 0) + 1
    elif verb == "retrieve" and room.get(item, 0):
        inventory.give(s, s, item)
        room[item] -= 1
        if not room[item]:
            del room[item]
    else:
        raise ValueError("item not here")
    return item


def already_owned(state, actor, item):
    info = state.get("things", {}).get(item, {})
    if inventory.usable(inventory.category(item, info), info):
        return False
    return bool(inventory.held(actor, item)) or any(
        room.get(item, 0) for room in state.get("storage", {}).values()
    )


def checkout(party, actor, item, cost, *, reason=None, payer=None, shop=None, base=None):
    if type(cost) is not int or cost < 0 or barter.active(party.state):
        raise ValueError("invalid amount")
    pending = {"bag": actor["bag"].copy()}
    inventory.give(party.state, pending, item)
    if cost and payer is None:
        bank.spend(party, cost, reason or item, sheet=actor)
    elif cost:
        from . import payers

        payers.charge(party, actor, payer, cost, item)
    actor["bag"] = pending["bag"]
    if shop and party.state.get("stores"):
        store = party.state["stores"][shop]
        store["prices"].setdefault(item, cost if base is None else base)
        shop_stock.sold(store, item, party.day)
    now = party.total()
    dates = actor.get("purchases", {})
    actor["purchases"] = {
        key: stamp for key, stamp in dates.items() if key != item and now - stamp <= PURCHASE_GRACE
    }
    actor["purchases"][item] = now
    if len(actor["purchases"]) > 100:
        del actor["purchases"][next(iter(actor["purchases"]))]


def perform(party, verb, arg, labels):
    s = party.state
    if verb in ("store", "retrieve"):
        return storage(s, verb, arg)
    if verb == "shop":
        key = arg or s["location"]
        if not arg and s.get("stores"):
            key = next((k for k in nearby(party) if prices(party, k) is not None), None)
        if key and prices(party, key) is not None:
            s["shop"] = key
            return key
    if verb == "jobhunt" and arg:
        toggle = alarms.controls(party, labels)
        if not toggle or arg != toggle[0]:
            raise ValueError("unavailable work alarm")
        if arg == "wake_on":
            s.pop("work_alarm_off", None)
        else:
            s["work_alarm_off"] = True
    if verb == "jobhunt":
        s["vacancies"] = s["turn"]
        s["applicant"] = s["name"]
        return " · ".join(
            [j["name"] for j in employment.contracts(s)] + list(life.openings(s, labels))
        )[:500]
    if verb == "purchase":
        price = (prices(party, s.get("shop")) or {}).get(arg)
        if price is not None and price > 0:
            checkout(party, s, arg, price, shop=s["shop"])
            return f"{arg} · {price}"
    raise ValueError("unavailable")


def work_choices(party, labels):
    s = party.state
    if (
        s.get("pending_scene")
        or s.get("scene_retry")
        or barter.active(s)
        or not daily.enabled(s, "jobs")
    ):
        return []
    rows = []
    jobs = employment.contracts(s)
    incomes = s.get("incomes", [])
    for index, job in enumerate(jobs, 1):
        rows.append(
            (
                "shift_job",
                job["name"],
                job,
                f"shift {index}" if employment.remaining(party, job) else None,
            )
        )
        rows.append(("quit_job", job["name"], job, f"quit {index}"))
    if career.ready(s):
        post = career.attached(s)
        rows.append(("promote", post["name"], post, "promote"))
    if not shift_play.playing(party):
        for index, job in enumerate(jobs, 1):
            if employment.remaining(party, job):
                rows.append(("play_shift", job["name"], job, f"shift play {index}"))
            if not commute.window(party, job):
                continue
            if not commute.here(party, job):
                rows.append(("commute_job", job["name"], job, f"shift commute {index}"))
            else:
                rows.append(("ask_shift", job["name"], job, f"shift ask {index}"))
    for row in incomes:
        rows.append(("scheduled_income", row["name"], row, None))
    if toggle := alarms.controls(party, labels):
        rows.append(toggle)
    taken = {row["name"].casefold() for row in jobs + incomes}
    for key, row in life.openings(s, labels).items():
        if key.casefold() not in taken and len(taken) < 40:
            rows.append(
                ("", key, row, "hire " + key if life.eligible(s, row) else None)
            )
    return rows


def work_tag(s, choices):
    # Numeric positions can change across releases without a new turn.
    moves = [(kind, title, command) for kind, title, _, command in choices]
    identity = (s["created_at"], s["turn"], s["name"], moves)
    return "job-" + sha256(repr(identity).encode()).hexdigest()[:24]


def work_card(party, labels):
    s = party.state
    rows = []
    choices = work_choices(party, labels)
    for action, title, row, command in choices:
        fields = [labels[action] if action else "", title]
        if action == "promote":
            higher = dict(s["career"], step=s["career"]["step"]+1)
            fields.extend([career.rank(higher, labels), str(row["pay"]*5//4)])
        elif action not in ("quit_job", "wake_on", "wake_off", "play_shift"):
            if row.get("gig"):
                fields.append(labels["gig"])
            hours_text = row.get("hours")
            if not hours_text:
                hours_text = "–".join(
                    f"{v // 60:02}:{v % 60:02}"
                    for v in (row.get("start", 0), row.get("end", 0))
                )
            fields.extend(
                [row.get("site"), hours_text, str(row["pay"]), row.get("needs")]
            )
        rows.append(
            {
                "label": " · ".join(filter(None, fields)),
                "available": bool(command),
                "button": labels[action or "hire_job"],
                "title": title,
                "kind": action or "hire_job",
                "detail": " · ".join(filter(None, fields[2:])),
            }
        )
    summary = ["💼", labels["jobs"]]
    if s.get("job") or s.get("seniority"):
        summary.extend(
            [
                f"{labels['shifts']} {s.get('seniority', s.get('job', {}).get('experience', 0))}",
                f"{labels['absences']} {s.get('missed_shifts', 0)}",
            ]
        )
    if career.enabled(s):
        summary.extend(career.summary(s, labels))
        summary.extend(career.alerts(party, labels))
    return {
        "вопрос": " · ".join(summary),
        "герой": s["name"],
        "tag": work_tag(s, choices),
        "варианты": rows,
        "kind": "jobs",
    }


def work_move(party, index, labels, tag):
    rows = work_choices(party, labels)
    if tag != work_tag(party.state, rows):
        raise ValueError("stale work menu")
    if type(index) is not int or not 0 <= index < len(rows) or not rows[index][-1]:
        raise ValueError("unavailable contract")
    return rows[index][-1]


def offers(s, labels):
    from .campaigns import Party

    if s.get("mode") != "open":
        return {}
    party = Party(s)
    out = {}
    if "shop" in s["actions"] and s.get("stores"):
        out["nearby_stores"] = [
            {"shop": k, "hours": row["hours"], "open": prices(party, k) is not None}
            for k, row in nearby(party).items()
        ]
    stock = prices(party, s.get("shop"))
    if stock is not None:
        out["shop_card"] = {
            "open": "purchase" in s["actions"],
            "shop": s["shop"],
            "money": str(bank.funds(party, party.actor)),
            "goods": [
                {"item": k, "price": str(price)}
                for k, price in stock.items()
                if price > 0
            ],
        }
    if (
        s.get("vacancies") == s["turn"]
        and not s.get("scene_retry")
        and not s.get("pending_scene")
        and s.get("applicant", s["name"]) == s["name"]
        and "hire" in s["actions"]
    ):
        out["choice_card"] = work_card(party, labels)
    return out


def translate(party, action, data, labels):
    s = party.state
    if action == "choice_card" and barter.active(s):
        return barter.command(s, data)
    if action == "shop_buy":
        item = data.get("item")
        if (
            not s.get("shop")
            or s["shop"] != data.get("shop")
            or not isinstance(item, str)
            or item not in (prices(party, s["shop"]) or {})
        ):
            raise ValueError("unknown item")
        return "purchase " + item
    if action == "choice_card":
        i = data.get("index")
        if (
            s.get("pending_scene")
            or s.get("vacancies") != s["turn"]
            or s.get("applicant", s["name"]) != s["name"]
        ):
            raise ValueError("stale choice")
        return work_move(party, i, labels, data.get("tag"))
    if action == "pay_debt":
        return "repay " + str(min(s.get("debt", 0), bank.funds(party, party.actor)))
    if action == "clinic" and data.get("what") in ("hospital", "admit 1", "admit 2"):
        return data["what"]
    raise ValueError("unsupported action")


RECORDS = {
    **dict.fromkeys(("магазин", "shop", "商店", "店舗"), "shop"),
    **dict.fromkeys(("товар", "goods", "商品"), "goods"),
    **dict.fromkeys(("вакансия", "vacancy", "职位", "求人"), "vacancy"),
}


def configure(s, kind, value):
    from .table import name, require

    require(not barter.active(s))
    parts = [name(field) for field in value.split("|")]
    key = parts[0]

    def amount(raw):
        require(raw.isascii() and raw.isdecimal() and 1 <= int(raw) <= 10**9)
        return int(raw)

    if kind == "shop":
        require(len(parts) in (2, 3) and hours.parse(parts[1]) is not None)
        stores = s.setdefault("stores", {})
        require(key not in stores and len(stores) < 100)
        stores[key] = {
            "place": parts[2] if len(parts) > 2 else s["location"],
            "hours": parts[1],
            "kind": "",
            "prices": {},
        }
    elif kind == "goods":
        require(len(parts) == 3 and key in s.get("stores", {}))
        row = s["stores"][key]
        stock = shop_stock.available(row)
        require(parts[1] in stock or len(stock) < 100)
        shop_stock.list_item(row, parts[1], amount(parts[2]))
    elif kind == "vacancy":
        require(len(parts) in (4, 5))
        employment.schedule(parts[2])
        posts = s.setdefault("openings", {})
        require(key not in posts and len(posts) < 100)
        posts[key] = {
            "site": parts[1],
            "hours": parts[2],
            "pay": amount(parts[3]),
            "needs": parts[4] if len(parts) == 5 else "",
        }
    else:
        raise ValueError("invalid record")
