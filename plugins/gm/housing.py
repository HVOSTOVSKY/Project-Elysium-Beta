"""Personal homes, room storage and leases on the party's shared map."""

import random
import zlib

from . import bank, barter, daily, economy, inventory

DISTRICTS: dict[str, tuple[str, float, int, str]] = {
    "центр": ("центр", 1.5, 1, "соседи — занятые люди, видят много и молчат"),
    "спальный": ("спальный район", 1.0, 1, "двор судачит: бабки у подъезда всё знают"),
    "промзона": ("промзона", 0.6, 2, "соседи — ночные смены, каждому всё равно"),
    "пригород": ("пригород", 0.8, 1, "коттеджи, собаки, любопытные камеры"),
    "глушь": (
        "глушь",
        0.4,
        3,
        "ближайший человек — за километр; зато всякое приходит само",
    ),
}

CLASSES: tuple[tuple[str, str, int], ...] = (
    ("каморка", "каморка под лестницей", 60),
    ("комната", "комната с чужими людьми", 140),
    ("квартира", "однушка", 300),
    ("апартаменты", "просторные апартаменты", 550),
    ("пентхаус", "пентхаус с видом", 1300),
)

PLAN_BY_CLASS: tuple[tuple[str, ...], ...] = (
    ("Каморка",),
    ("Комната", "Общая кухня", "Общий санузел"),
    ("Комната", "Кухня", "Ванная", "Прихожая"),
    ("Спальня", "Гостиная", "Кухня", "Ванная", "Прихожая", "Кабинет"),
    (
        "Спальня",
        "Гостиная",
        "Кухня",
        "Ванная",
        "Гардеробная",
        "Кабинет",
        "Терраса",
        "Прихожая",
    ),
)


def contains(home, here):
    return bool(home and (here == home.get("place", "Дом") or here in home.get("floor", {}).values()))


def search_risk(home, count):
    if not count:
        return 0
    danger = DISTRICTS.get(home.get("district"), DISTRICTS["спальный"])[2]
    grade = home.get("grade") or next(
        (i for i, (key, *_) in enumerate(CLASSES, 1) if key == home.get("class")), 1
    )
    return max(10, min(90, 30 + danger * 20 - grade * 8))


def can_search(party, actor):
    s = party.state
    hero = s if actor == s["name"] else s["heroes"][actor]
    return (
        daily.enabled(s, "law") and daily.enabled(s, "housing")
        and contains(hero.get("home"), s["location"])
        and s.get("_searches", {}).get(actor) != [s["location"], party.total()]
    )


def search(party, actor, labels):
    _require(can_search(party, actor))
    s = party.state
    place, minute = s["location"], party.total()
    s.setdefault("_searches", {})[actor] = [place, minute]
    items = s.get("_hiding", {}).get(actor, [])
    if not items:
        return labels["no_hides"]
    hero = s if actor == s["name"] else s["heroes"][actor]
    seed = zlib.crc32(f"{party.key}:{actor}:{place}:{minute}".encode())
    if seed % 100 >= search_risk(hero["home"], len(items)):
        return labels["missed"]
    item = sorted(items)[seed // 100 % len(items)]
    return labels["found"].format(item=item)


def another_home(s, place):
    return any(
        contains(hero.get("home"), place) for hero in s.get("heroes", {}).values()
    ) and not contains(s.get("home"), place)


def room_name(home, key, labels):
    if key == home.get("initial_room"):
        return key
    return labels.get(key, key) if "place" not in home or home.get("standard_rooms") else key


def plan(home, lines):
    labels = dict(zip(ROOMS, lines["residence"]["rooms"], strict=True))
    return {"place": home.get("place", "Дом"), "rooms": [room_name(home, k, labels) for k in home["rooms"]]}


def payment(home):
    return home.get("payment", home.get("weekly", 0))


def connect(s, place, *, origin=None):
    graph = s.setdefault("map", {})
    origin = origin or s["location"]
    if origin != place:
        for a, b in ((origin, place), (place, origin)):
            ways = graph.setdefault(a, {}).setdefault("exits", [])
            if b not in ways:
                ways.append(b)


KEYWORDS = {"home", "жильё", "жилье", "住居", "住房"}
ROOMS = tuple(dict.fromkeys(room for plan in PLAN_BY_CLASS for room in plan))


def link_plan(s, home, names):
    from . import atlas

    graph = s.get("map", {})
    place = home["place"] = atlas.resolve(s, home["place"])
    _require(not graph.get(place, {}).get("room_of"))
    here = s["location"]
    # A party may have vacated its lease while still standing in a room.
    origin = graph.get(here, {}).get("room_of") or here
    for hero in (s, *s.get("heroes", {}).values()):
        other = hero.get("home")
        if other and other is not home:
            rooms = other.get("floor", {}).values()
            _require(place not in rooms)
            if here in rooms:
                origin = other["place"]
    # Exits without a map entry are already public addresses. An existing room
    # of this building may be reused when sharing a home or renewing a lease.
    reserved = {
        address.casefold() for address in atlas.known(s)
        if graph.get(address, {}).get("room_of") != place
    }
    connect(s, place, origin=origin)
    link_rooms(s, home, names, {}, reserved=reserved)
    for address in {origin, place, *home["floor"].values()}:
        _require(len(s["map"].get(address, {}).get("exits", ())) <= 32)


def link_rooms(s, home, names, registered, *, reserved=()):
    """Connect the floor without creating a road from the party's current location."""
    from . import atlas

    place = home["place"]
    floor = {}
    for key, label in zip(home["rooms"], names, strict=True):
        if key in registered:
            dest = registered[key]
        elif key == home.get("initial_room"):
            dest = key
        else:
            suffix = f" · {label.replace(',', '，')}"
            dest = place[: 100 - len(suffix)] + suffix
            for attempt in range(2, 34):
                if dest.casefold() not in reserved:
                    dest = atlas.resolve(s, dest)
                    existing = s.get("map", {}).get(dest)
                    if dest not in floor.values() and (existing is None or existing.get("room_of") == place):
                        break
                suffix = f" · {attempt} · {label.replace(',', '，')}"
                dest = place[: 100 - len(suffix)] + suffix
            else:
                raise ValueError("room address unavailable")
            s.setdefault("map", {}).setdefault(dest, {})["room_of"] = place
        floor[key] = dest
        connect(s, dest, origin=place)
    home["floor"] = floor


def _require(ok):
    if not ok:
        raise ValueError("invalid housing request")


def configure(party, value):
    from .roads import location
    from .table import person

    s = party.state
    fields = [v.strip() for v in value.split("|")]
    _require(daily.enabled(s, "housing") and 4 <= len(fields) <= 15 and all(fields))
    who, place, price, *rooms = fields
    place = location(place)
    target = person(s, who)
    _require(not target.get("home") and not target.get("dead"))
    _require(price.isascii() and price.isdecimal() and int(price) <= 10**9)
    _require(not barter.active(s) or int(price) == 0)
    _require(len({room.casefold() for room in rooms}) == len(rooms))
    _require(all(len(room) <= 48 for room in rooms))
    target["home"] = {
        "place": place, "weekly": int(price), "due": party.day + 7,
        "rooms": {room: {} for room in rooms}, "event_at": party.total(),
    }
    link_plan(s, target["home"], rooms)


def _price(district, index, state=None):
    return economy.price(state or {}, round(CLASSES[index][2] * DISTRICTS[district][1]))


def _transfer(s, room, what, put):
    bag = s["bag"]
    source, target = (bag, room) if put else (room, bag)
    _require(source.get(what, 0) > 0)
    if not put:
        inventory.capacity(s, {"bag": {**bag, what: bag.get(what, 0) + 1}})
    if put:
        inventory.consume(s, what)
    else:
        room[what] -= 1
        if not room[what]:
            del room[what]
    target[what] = target.get(what, 0) + 1


def perform(party, verb, arg, goods, lines=None):
    s = party.state
    first, _, second = arg.partition("|")
    home = s.get("home")
    if verb == "rent":
        index = next((i for i, v in enumerate(CLASSES) if second == v[0]), None)
        _require(not home and first in DISTRICTS and index is not None)
        rent = _price(first, index, s)
        bank.spend(party, rent, verb)
        place = "Дом"
        if any(h.get("home", {}).get("place", "Дом") == place for h in s.get("heroes", {}).values() if h.get("home")):
            place += " · " + s["name"]
        _require(not set(place) & {",", "|"})
        s["home"] = {
            "place": place, "standard_rooms": True,
            "district": first, "class": second, "weekly": rent, "due": party.day + 7,
            "rooms": {k: {} for k in PLAN_BY_CLASS[index]}, "event_at": party.total(),
        }
        home = s["home"]
        link_plan(s, home, plan(home, lines)["rooms"] if lines else list(home["rooms"]))
        return str(rent)
    _require(home)
    if verb == "leavehome":
        _require(not arg and not any(home["rooms"].values()))
        for key in ("_hiding", "_searches"):
            s.get(key, {}).pop(s["name"], None)
        del s["home"]
        return ""
    if verb == "hidehome":
        notes = s.setdefault("_hiding", {}).setdefault(s["name"], [])
        _require(arg and len(arg) <= 120 and arg not in notes)
        notes.append(arg)
        return ""
    if verb == "searchhome":
        _require(not arg)
        return search(party, s["name"], lines["residence"])
    _require(verb in ("stash", "take") and contains(home, s["location"]))
    _require(first in home["rooms"] and second)
    _transfer(s, home["rooms"][first], second, verb == "stash")
    return (goods or {}).get(second, second)


def event_pool(home, labels, has_notes):
    noise, letter, leak, landlord, intercom, lock, theft, boots = labels["events"]
    pool = [noise, letter]
    if has_notes:
        pool.append(leak)
    if payment(home):
        pool.append(landlord)
    pool.extend((intercom, lock))
    if DISTRICTS.get(home.get("district"), DISTRICTS["спальный"])[2] >= 2:
        pool.extend((theft, boots))
    return pool


def events(party, old, labels):
    s = party.state
    if not daily.enabled(s, "housing") or party.total() <= old:
        return
    for hero in (s, *s.get("heroes", {}).values()):
        home = hero.get("home")
        if hero.get("dead") or not contains(home, s["location"]):
            continue
        last = home.setdefault("event_at", old)
        seed = f"{party.key}:жильё:{hero['name']}:{last}".encode()
        rng = random.Random(zlib.crc32(seed))
        if party.total() - last < rng.randint(360, 720):
            continue
        pool = event_pool(home, labels, bool(s.get("_hiding", {}).get(hero["name"])))
        home["event_at"] = party.total()
        yield hero["name"] + " · " + rng.choice(pool)


def _offer(key, title, detail, label, command=""):
    return {
        "key": key, "title": title, "detail": detail, "label": label,
        "enabled": bool(command), "_command": command,
    }


def _group(key, title, items):
    return {"key": key, "title": title, "items": items}


def _rentals(party, labels, rooms):
    funds = bank.spendable(party, party.state)
    groups = []
    for i, district in enumerate(DISTRICTS):
        items = []
        for j, (kind, *_) in enumerate(CLASSES):
            cost = _price(district, j, party.state)
            title = labels["types"][j] + " · " + labels["weekly"].format(cost=cost)
            detail = ", ".join(rooms[r] for r in PLAN_BY_CLASS[j])
            if cost > funds:
                detail += " · " + labels["missing"].format(amount=cost - funds)
            items.append(_offer(f"c{j}", title, detail, labels["rent"],
                                f"rent {district}|{kind}" if cost <= funds else ""))
        groups.append(_group(f"d{i}", labels["districts"][i], items))
    return labels["funds"].format(amount=funds), groups


def _storage(s, name, room, labels, goods):
    for key, items in (("take", room), ("stash", s["bag"])):
        for item, count in items.items():
            if not count:
                continue
            title = f"{goods.get(item, item)} × {count}"
            location = labels["stored" if key == "take" else "carried"]
            if key == "take":
                try:
                    inventory.capacity(s, {"bag": {**s["bag"], item: s["bag"].get(item, 0) + 1}})
                except ValueError:
                    yield _offer(key + ":" + item, title, labels["full"], labels[key])
                    continue
            yield _offer(key + ":" + item, title, location, labels[key], f"{key} {name}|{item}")


def _residence(party, labels, rooms, goods):
    from .roads import paths

    s = party.state
    home = s["home"]
    place = home.get("place", "Дом")
    at_home = contains(home, s["location"])
    name = home.get("place", labels["title"])
    if "class" in home:
        grade = next(i for i, row in enumerate(CLASSES) if row[0] == home["class"])
        name = labels["types"][grade] + " · " + labels["districts"][list(DISTRICTS).index(home["district"])]
    bill = labels["owned"]
    if home.get("tenure") in ("у родных", "общежитие", "служебное", "у партнёра"):
        bill = labels["free"]
    cost = payment(home)
    if cost:
        period = home.get("period", 7)
        bill = labels["weekly" if period == 7 else "interval"].format(cost=cost, days=period)
        bill += " · " + labels["due"].format(day=home["due"])
    manage = []
    if not at_home:
        reachable = s.get("map_free") or place in paths(s)
        manage.append(_offer("return", labels["return"], "" if reachable else labels["unreachable"],
                             labels["go"], f"travel {place}|walk" if reachable else ""))
    occupied = any(home["rooms"].values())
    manage.append(_offer("leave", labels["leave"], labels["occupied"] if occupied else labels["warning"],
                         labels["leave"], "" if occupied else "leavehome"))
    count = s.get("hidden_count", len(s.get("_hiding", {}).get(s["name"], [])))
    if count:
        bill += " · " + labels["hidden"].format(count=count, risk=search_risk(home, count))
        manage[-1]["detail"] += " " + labels["erase"]
    if "hidehome" in s["actions"]:
        manage.append(_offer("hide", labels["hide"], labels["hint"], labels["hide"], "hidehome"))
    if "searchhome" in s["actions"]:
        manage.append(_offer("search", labels["search"], labels["warning_search"], labels["search"], "searchhome"))
    groups = [_group("place", name, manage)]
    for i, (key, stored) in enumerate(home["rooms"].items()):
        room = room_name(home, key, rooms)
        if at_home:
            items = list(_storage(s, key, stored, labels, goods))
            destination = home.get("floor", {}).get(key)
            if destination and destination != s["location"]:
                items.insert(0, _offer("enter", room, "", labels["enter"], f"travel {destination}|walk"))
        else:
            items = [_offer("stock", f"{goods.get(k, k)} × {n}", labels["away"], "") for k, n in stored.items()]
        if not items:
            items = [_offer("empty", labels["empty"], "" if at_home else labels["away"], "")]
        groups.append(_group(f"r{i}", room, items))
    return name + " · " + bill, groups


def _visible(s):
    actions = s.get("actions", [])
    return "rent" in actions or ("leavehome" in actions and s.get("home"))


def _catalog(party, lines):
    s = party.state
    _require(_visible(s))
    labels = lines["residence"]
    rooms = dict(zip(ROOMS, labels["rooms"], strict=True))
    if s.get("home"):
        summary, groups = _residence(party, labels, rooms, lines["panel"]["goods"])
    else:
        summary, groups = _rentals(party, labels, rooms)
    return {
        "title": labels["title"], "summary": economy.label(party.state, summary), "groups": groups,
        "selector": labels["room" if s.get("home") else "section"], "confirm": labels["confirm"],
    }


def card(party, lines):
    if not _visible(party.state):
        return {}
    book = _catalog(party, lines)
    for section in book["groups"]:
        for op in section["items"]:
            del op["_command"]
    return book


def command(party, lines, data):
    for section in _catalog(party, lines)["groups"]:
        if data.get("section") == section["key"]:
            for op in section["items"]:
                if data.get("choice") == op["key"] and op["enabled"]:
                    if op["_command"] == "hidehome":
                        from .table import name

                        return "hidehome " + name(data.get("note"), 120)
                    return op["_command"]
    raise ValueError("unknown or unavailable offer")
