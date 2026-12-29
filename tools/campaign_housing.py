"""Restore the reviewed homes and resolve their floor plans against the saved map."""

from collections import defaultdict

from plugins.gm import housing, roads
from plugins.gm.table import name, require
from tools.campaign_finance import number


def rental_terms(row, owner, place, homes, bills, day):
    kind = row.get("вид", "аренда")
    require(
        kind
        in (
            "аренда",
            "своё",
            "своя",
            "собственность",
            "у родных",
            "общежитие",
            "служебное",
            "у партнёра",
        )
    )
    amount = number(row, "плата", 0)
    period = number(row, "период аренды", 7, 1)
    label = f"Аренда: {place}"[:60]
    matches = []
    for bill in bills:
        if not isinstance(bill, dict):
            continue
        if bill.get("кто"):
            if bill.get("кто") == owner and bill.get("система") == "жильё":
                matches.append(bill)
        elif bill.get("что") == label:
            require(
                sum(
                    f"Аренда: {h.get('место') or h.get('где')}"[:60] == label
                    for h in homes.values()
                    if isinstance(h, dict)
                )
                == 1
            )
            matches.append(bill)
        elif (
            str(bill.get("что")).casefold() == "аренда"
            and amount
            and bill.get("сумма") == amount
        ):
            require(len(homes) == 1)
            matches.append(bill)
    require(len(matches) <= 1)
    if kind != "аренда":
        require(not matches and not amount)
        return {"weekly": 0, "tenure": kind}
    bill = matches[0] if matches else {}
    if matches:
        amount = number(bill, "сумма", 0, 1)
        period = number(bill, "раз в", period, 1)
    if not amount:
        raise ValueError("review the missing rental price before importing housing")
    due = number(bill, "следующий", day + period, 1)
    if period == 7:
        return {"weekly": amount, "due": due}
    return {"weekly": 0, "payment": amount, "period": period, "due": due}


def saved_addresses(s):
    names = defaultdict(set)
    for origin, site in s["map"].items():
        names[origin.casefold()].add(origin)
        for dest in site["exits"]:
            names[dest.casefold()].add(dest)
    names[s["location"].casefold()].add(s["location"])
    return names


def address(names, raw):
    value = roads.location(raw)
    options = names[value.casefold()]
    if not options:
        options.add(value)
    if len(options) != 1:
        raise ValueError("ambiguous place names on the saved floor plan")
    return next(iter(options))


def connect_plans(s, plans, reserved):
    entrances = {home["place"] for home, _ in plans}
    owners = {}
    for home, registered in plans:
        for dest in registered.values():
            if (
                dest in entrances
                or owners.setdefault(dest, home["place"]) != home["place"]
            ):
                raise ValueError("a room cannot connect two different homes")
    for home, registered in plans:
        housing.link_rooms(s, home, home["rooms"], registered, reserved=reserved)
        for place in (home["place"], *home["floor"].values()):
            if len(s["map"][place]["exits"]) > 32:
                raise ValueError("too many exits on the restored floor plan")


def restore(s, world, *, include_hidden=False):
    homes = world.get("жильё", {})
    bills = world.get("расходы", [])
    events = world.get("жильё_события", {})
    require(
        isinstance(homes, dict) and isinstance(events, dict) and isinstance(bills, list)
    )
    now = s["hour"] * 60 + s["minute"]
    skipped = 0
    plans = []
    names = saved_addresses(s)
    for actor in (s, *s["heroes"].values()):
        who = actor["name"]
        if who not in homes:
            continue
        row = homes[who]
        require(isinstance(row, dict))
        saved_place = roads.location(row.get("место") or row.get("где"))
        place = address(names, saved_place)
        district = row.get("район", "спальный")
        require(district in housing.DISTRICTS)
        grade = number(row, "класс", 3, 1, 5)
        locations = row.get("подлокации", [])
        facilities = row.get("комнаты", [])
        require(isinstance(locations, list) and isinstance(facilities, list))
        rooms = [name(k, 60) for k in locations]
        registered = {key: address(names, key) for key in rooms}
        # A facility can also be a named destination on the original floor plan.
        on_plan = {key.casefold() for key in rooms}
        extra = [name(k, 48) for k in facilities]
        require(len({key.casefold() for key in extra}) == len(extra))
        rooms.extend(key for key in extra if key.casefold() not in on_plan)
        require(len(rooms) <= 12 and all("|" not in k for k in rooms))
        require(len({k.casefold() for k in rooms}) == len(rooms))
        hidden = row.get("тайники", {})
        require(isinstance(hidden, dict))
        if include_hidden:
            notes = [name(value, 120) for value in hidden.values()]
            require(len(notes) == len(set(notes)))
            if notes:
                s.setdefault("_hiding", {})[who] = notes
            visits = world.get("обыски_жилья", {})
            require(isinstance(visits, dict))
            if who in visits:
                mark = visits[who]
                require(isinstance(mark, list) and len(mark) == 2)
                require(type(mark[1]) is int and 0 <= mark[1] <= now)
                if mark[1] == now and roads.location(mark[0]).casefold() == s["location"].casefold():
                    s.setdefault("_searches", {})[who] = [s["location"], now]
        else:
            skipped += len(hidden)
        since = number(row, "с", 0, 0, now)
        last = number(events, who, since if "с" in row else now, 0, now)
        actor["home"] = {
            "place": place,
            "district": district,
            "grade": grade,
            "standard_rooms": not rooms,
            "rooms": {k: {} for k in rooms or housing.PLAN_BY_CLASS[grade - 1]},
            "event_at": max(since, last),
            **rental_terms(row, who, saved_place, homes, bills, now // 1440 + 1),
        }
        plans.append((actor["home"], registered))
    connect_plans(s, plans, names.keys())
    return skipped
