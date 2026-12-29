"""Campaign roads, walking times and transport estimates in the current era."""

import heapq
import random
import re

from . import barter, economy, weather
from .campaigns import Party, checked, public
from .sites import same_site

KEY = "дороги"
HOME = re.compile(
    r"\b(?:дом\b|кухн|комнат|спальн|зало?\b|квартир|покои|ванн|гостин|коридор|поместь|замок|башн|дворец|отель|home\b|room\b|bedroom|kitchen|hall\b|castle|house\b|apartment)|部屋|自宅|卧室|厨房|寝室|台所",
    re.I,
)
WILD = re.compile(
    r"\b(?:лес(?:у|а|ом|ная|ной|ные)?\b|логов|данж|пещер|подземел|гробниц|руин|болот|долин|скал|ущель|троп|перевал|лагер|пустош|пустын|шахт|лабиринт|forest|cave|valley|ruins|jungle|swamp|desert|dungeon|wilderness|mountain)|森林|洞窟|洞穴|荒野|沙漠|砂漠|峡谷",
    re.I,
)
TOWN = re.compile(
    r"\b(?:город|рынок|площ|улиц|квартал|порт|гаван|станци|деревн|магазин|city|street|station|market|port|town|village|shop)|市街|市场|駅|车站|村庄|商店",
    re.I,
)
WET = re.compile("дожд|ливень|ливн|морос|гроз|снег|метел|слякот", re.I)
RIDES = {
    "современность": ("taxi", "bus"),
    "старина": ("cab", "cart"),
    "фэнтези": ("carriage", "cart"),
    "будущее": ("airtaxi", "monorail"),
}


def location(value):
    key = public(checked(value, 100))
    if not key or "|" in key or "," in key:
        raise ValueError("invalid location")
    return key


def edge(a, b):
    return "|".join(sorted((a.strip().lower(), b.strip().lower())))


def split_exit(s, origin, raw):
    dest, marker, value = raw.strip().rpartition(" @ ")
    if not marker or not re.match(r"[+\-0-9]", value):
        return location(raw)
    dest = location(dest)
    if not re.fullmatch(r"[0-9]{1,4}m", value) or not 1 <= int(value[:-1]) <= 1440:
        raise ValueError("invalid road duration")
    s["ledger"].setdefault(KEY, {})[edge(origin, dest)] = int(value[:-1])
    return dest


def exits(s, origin):
    times = s["ledger"].get(KEY, {})
    for dest in s.get("map", {}).get(origin, {}).get("exits", []):
        minutes = times.get(edge(origin, dest))
        yield f"{dest} @ {minutes}m" if minutes else dest


def wild(s, name):
    about = s.get("map", {}).get(name, {}).get("about", "")
    return not TOWN.search(name) and bool(
        WILD.search(name) or (WILD.search(about) and not TOWN.search(about))
    )


def duration(s, a, b):
    if not a or not b or a.strip().casefold() == b.strip().casefold():
        return 0
    recorded = s["ledger"].get(KEY, {}).get(edge(a, b))
    if recorded:
        return recorded
    if same_site(a, b):
        return 2
    if wild(s, a) or wild(s, b):
        return 40
    home, there = bool(HOME.search(a)), bool(HOME.search(b))
    if home and there:
        return 3
    return 15 if home != there else 12


def paths(s):
    """Minimize minutes, then hops. Only listed exits may be traversed."""
    origin = s["location"]
    best = {origin: (0, 0)}
    queue = [(0, 0, origin, [])]
    routes = {}
    while queue:
        total, hops, name, path = heapq.heappop(queue)
        if best[name] != (total, hops):
            continue
        if name != origin:
            routes[name] = (path, total)
        for dest in s.get("map", {}).get(name, {}).get("exits", []):
            cost = (total + duration(s, name, dest), hops + 1)
            if dest not in best or cost < best[dest]:
                best[dest] = cost
                heapq.heappush(queue, (*cost, dest, [*path, dest]))
    return routes


def indoors(s, dest):
    from .housing import contains

    home = s.get("home")
    return contains(home, s["location"]) and contains(home, dest)


def estimate(party, dest, path, base, lines):
    s = party.state
    src = s["location"]
    if indoors(s, dest):
        return {"walk": {"minutes": 1, "base_minutes": 1, "cost": 0, "vehicle": "walk",
                         "label": lines["road_modes"]["walk"] + " · " + lines["road_time"].format(minutes=1)}}
    rng = random.Random(f"{src}>{dest}:{party.day}")
    crossing = bool(HOME.search(src)) != bool(HOME.search(dest))
    foot_only = any(wild(s, n) for n in (src, *path))
    fast, local = RIDES.get(party.era(), RIDES["современность"])
    offers = {}
    wet = WET.search(weather.weather_of(party, party.day))
    night = s["hour"] % 24 >= 22 or s["hour"] % 24 < 5

    def add(code, vehicle, minutes, cost=0):
        if cost and barter.active(s):
            return
        cost = economy.price(s, cost)
        base_minutes = minutes
        if code == "walk" and wet:
            minutes = round(minutes * 1.2)
        if night:
            minutes = round(minutes * 1.1)
        minutes = max(1, minutes)
        if minutes > 1440:
            return
        label = (
            lines["road_modes"][vehicle]
            + " · "
            + lines["road_time"].format(minutes=minutes)
        )
        if cost:
            label += " · " + lines["road_cost"].format(cost=cost)
        offers[code] = {
            "minutes": minutes,
            "base_minutes": base_minutes,
            "cost": cost,
            "vehicle": vehicle,
            "label": label,
        }

    if len(path) == 1 and same_site(src, dest):
        add("walk", "walk", base if base is not None else duration(s, src, dest))
        return offers
    if base is None:
        if foot_only:
            add("walk", "walk", 30 + rng.randint(0, 60))
        elif crossing:
            add("fast", fast, 35 + rng.randint(0, 15), 1200 + rng.randint(0, 6) * 100)
            add("local", local, 65 + rng.randint(0, 20), 60)
            add("walk", "walk", 100 + rng.randint(0, 40))
        elif HOME.search(src):
            add("walk", "walk", 2 + rng.randint(0, 2))
        else:
            add("walk", "walk", 20 + rng.randint(0, 20))
            add("fast", fast, 12 + rng.randint(0, 10), 400 + rng.randint(0, 4) * 100)
        return offers
    add("walk", "walk", base)
    if not foot_only:
        price = (
            1200 + rng.randint(0, 6) * 100
            if crossing
            else 400 + rng.randint(0, 4) * 100
        )
        add("fast", fast, round(base * 0.4), price)
        if crossing:
            add("local", local, max(2, round(base * 0.7)), 60)
    return offers


def plan(s, names, lines):
    party = Party(s)
    found = paths(s)
    trips = {}
    for dest in names:
        if dest == s["location"] or (dest not in found and not s.get("map_free")):
            continue
        path, base = found.get(dest, ([dest], None))
        trips[dest] = estimate(party, dest, path, base, lines)
    return {
        "routes": {d: path for d, (path, _) in found.items()},
        "trips": trips,
        "roads_label": lines["roads_label"],
    }


def learn_walk(s, dest, minutes, journey):
    """Only infer two-way exits while exploring unmapped ground on foot."""
    if not (s["freeplay"] and s["map_free"] and minutes):
        return
    if journey and (journey["mode"] != "walk" or journey["via"]):
        return
    src = s["location"]
    graph = s.setdefault("map", {})
    mapped = set(graph)
    for row in graph.values():
        mapped.update(row.get("exits", []))
    if {src, dest} <= mapped or len(src) > 100 or "|" in src or "," in src:
        return
    for a, b in ((src, dest), (dest, src)):
        exits = graph.get(a, {}).get("exits", [])
        if b in exits or len(exits) >= 32:
            return
    for a, b in ((src, dest), (dest, src)):
        row = graph.setdefault(a, {"exits": [], "about": "", "faction": ""})
        row["visited"] = True
        row.setdefault("exits", []).append(b)
    if journey:
        minutes = journey["base_minutes"]
    if HOME.search(src) and HOME.search(dest):
        minutes = min(3, minutes)
    times = s["ledger"].setdefault(KEY, {})
    key = edge(src, dest)
    times[key] = min(times.get(key, minutes), minutes)


def depart(party, arg, lines):
    """Requote against the selected hero and current revision, never client prices."""
    from . import bank

    s = party.state
    src = s["location"]
    dest, marker, mode = arg.partition("|")
    from . import atlas
    from .home_start import destination

    dest = destination(s, atlas.resolve(s, dest), lines)
    mode = mode.strip()
    if not marker and indoors(s, dest):
        marker, mode = "|", "walk"
    if src.casefold() == dest.casefold():
        raise ValueError("already here")
    if marker:
        found = paths(s).get(dest)
        if not found and not s["map_free"]:
            raise ValueError("no route")
        path, base = found or ([dest], None)
    else:
        direct = dest in s.get("map", {}).get(src, {}).get("exits", [])
        if not direct and not s["map_free"]:
            raise ValueError("no exit")
        base = s["ledger"].get(KEY, {}).get(edge(src, dest))
        if not base and same_site(src, dest):
            base = duration(s, src, dest)
        if not base or not s["freeplay"]:
            return dest, None
        path, mode = [dest], "walk"
    offers = estimate(party, dest, path, base, lines)
    if mode not in offers:
        raise ValueError("transport unavailable")
    funds = bank.funds(party, party.actor)
    requested = mode
    if offers[mode]["cost"] > funds:
        mode = next(
            (
                key
                for key in ("local", "walk")
                if key in offers and offers[key]["cost"] <= funds
            ),
            None,
        )
        if not mode:
            raise ValueError("insufficient funds")
    ticket = offers[mode]
    if ticket["cost"]:
        bank.spend(party, ticket["cost"], "travel")
    journey = dict(
        ticket,
        mode=mode,
        requested=requested,
        origin=src,
        destination=dest,
        via=path[:-1],
    )
    event = encounter(party, journey, lines)
    if event:
        journey["event"] = event
    return dest, journey


def encounter(party, journey, lines):
    minutes = journey["minutes"]
    if minutes < 10:
        return ""
    src, dest = journey["origin"], journey["destination"]
    remote = any(wild(party.state, n) for n in (src, *journey["via"], dest))
    chance = next(
        p
        for threshold, p in ((180, 0.45), (60, 0.35), (30, 0.30), (10, 0.20))
        if minutes >= threshold
    )
    rng = random.Random(
        f"{party.key}:{src.casefold()}>{dest.casefold()}:{party.day}:дорога"
    )
    if rng.random() >= min(0.6, chance * (1.5 if remote else 1)):
        return ""
    pool = ["dog", "traveller", "music"]
    if remote:
        pool.extend(("camp", "tracks"))
    elif TOWN.search(src) or TOWN.search(dest):
        pool.extend(("procession", "crowd"))
    if party.era() in {"фэнтези", "старина"}:
        pool.append("wheel")
    elif not remote:
        pool.append("patrol")
    return lines["road_events"][rng.choice(pool)]


TRAVEL = {
    "walk": r"(?:(?:иду |пойду )?пешком (?:до|в|к) |walk to |步行到)(.+)|(.+)まで歩く",
    "fast": r"(?:(?:еду |поеду )?на (?:такси|аэротакси|экипаже|извозчике) (?:до|в|к) |take a (?:taxi|cab|carriage|coach) to |坐(?:出租车|马车)到)(.+)|(.+)まで(?:タクシー|馬車)で行く",
    "local": r"(?:(?:еду |поеду )?на (?:автобусе|монорельсе|телеге) (?:до|в|к) |take the (?:bus|monorail|cart) to |坐(?:公交车|单轨列车)到)(.+)|(.+)まで(?:バス|モノレール)で行く",
}


def spoken(state, message):
    """Require an explicit mode and exactly one full known destination."""
    from .atlas import known

    for code, pattern in TRAVEL.items():
        match = re.fullmatch(pattern, message.rstrip(".!。！"), re.I)
        if not match:
            continue
        requested = (match[1] or match[2]).strip().casefold()
        matches = [p for p in known(state) if p.casefold() == requested]
        if len(matches) == 1:
            return f"travel {matches[0]}|{code}"
    return None
