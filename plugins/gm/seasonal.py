"""Seasonal clothing, weather exposure and persistent per-actor reminders."""

import re

from . import daily, housing, weather

OVERRIDE = "сезон_вручную"
REMINDER = "сезон_нота"
PRESSURE = "погода_давит"
INTERVAL = 240
SEASONS = ("зима", "весна", "лето", "осень")
_SHELTER = re.compile(
    r"\b(?:дом[ауе]?|комнат\w*|спальн\w*|квартир\w*|камера|больниц\w*|палат[ае]|"
    r"крыт\w*|подземн\w*|парковк\w*|зал|магазин|офис|тюрьм\w*|кафе|гостиниц\w*|"
    r"home|house|apartment|bedroom|room|cell|hospital|shop|office|cafe|inn|hotel|"
    r"underground|covered|indoor|prison|mall)\b|部屋|自宅|寝室|病院|室内|屋内|牢屋|"
    r"商店|住宅|监狱|医院|卧室|房间|公寓|家里|地下|商场|監獄|屋根付き|^家$",
    re.I,
)
_OPEN = re.compile(
    r"\b(?:улиц\w*|парк[ауе]?|двор[ае]?|площад\w*|тротуар\w*|остановк\w*|набережн\w*|пляж\w*|"
    r"street|avenue|road|square|park|beach|yard|pier|promenade|sidewalk|outdoors)\b|"
    r"大通り|公園|広場|浜辺|屋外|街道|公园|广场|海滩|户外",
    re.I,
)
_WINTER = re.compile(
    r"\b(?:зимн|шерстян|мехов|шуб|термо|т[её]пл|пуховик|дубл[её]нк|свитер|вареж|шарф|валенк|ушанк|"
    r"winter\b|wool(?:en|len)?\b|fur\b|thermal\b|snow boots|parka|down jacket|mittens)|"
    r"防寒|冬用|ダウンジャケット|毛皮|冬季|羽绒|羊毛|皮草|雪地靴",
    re.I,
)
_SUMMER = re.compile(
    r"\b(?:летн|пляжн|сарафан|босонож|сандал|шорт|шл[её]пан|вьетнамк|summer\b|sandals?\b|"
    r"shorts\b|sundress|flip.flops)|夏用|サンダル|短パン|夏季|凉鞋|短裤",
    re.I,
)
_OUTER = re.compile(
    r"\b(?:пальто|пуховик|шуб|дубл[её]нк|куртк|плащ|тренч|coat\b|raincoat\b|jacket\b|parka\b|cloak\b)|"
    r"コート|ジャケット|外套|羽绒服|大衣",
    re.I,
)
_SHOES = re.compile(
    r"босонож|сандал|шл[её]пан|вьетнамк|sandals?|flip.flops|サンダル|凉鞋", re.I
)
_LIGHT = re.compile(r"сарафан|шорт|shorts\b|sundress|短パン|短裤", re.I)


def category(s, item):
    from . import wardrobe

    slot = wardrobe.slot(s, item).casefold()
    if slot in wardrobe.PROTECTED:
        return ""
    if slot in ("outer", "outerwear", "coat", "верхняя") or _OUTER.search(item):
        return "верхняя"
    if slot in ("shoes", "feet", "footwear", "обувь") or _SHOES.search(item):
        return "обувь"
    if slot in ("socks", "tights", "чулки"):
        return "чулки"
    return slot


def tier(s, item):
    warmth = s.get("things", {}).get(item, {}).get("effects", {}).get("тепло")
    if type(warmth) is int and warmth:
        return "cold" if warmth > 0 else "warm"
    tag = s.get("wardrobe_catalog", {}).get(item, {}).get("season")
    if tag:
        return tag
    if _SUMMER.search(item) and not _WINTER.search(item):
        return "warm"
    if _WINTER.search(item):
        return "cold"
    return "mid" if _OUTER.search(item) else ""


def warning(s, item, season):
    if not category(s, item) or not daily.enabled(s, "seasonal"):
        return ""
    kind = tier(s, item)
    if season == "лето" and (
        kind == "cold"
        or re.search(
            r"пальто|тренч|дождевик|raincoat|trench coat|レインコート|雨衣", item, re.I
        )
    ):
        return "hot"
    if kind == "warm" and season in ("зима", "весна", "осень"):
        return "cold"
    return ""


def sheltered(s):
    from . import wardrobe

    place = s.get("location", "")
    return (
        not place
        or s.get("ward")
        or s.get("custody")
        or s.get("dead")
        or s.get("awaiting_hero")
        or s.get("hp", 0) <= 0
        or _SHELTER.search(place)
        or wardrobe.CLOSET.search(place)
        or any(
            housing.contains(hero.get("home"), place)
            for hero in (s, *s.get("heroes", {}).values())
        )
    )


def issues(s, season, labels):
    if sheltered(s) or not daily.enabled(s, "seasonal"):
        return []
    gear = [(category(s, item), item) for item in s.get("gear", {}).values()]
    if season == "лето":
        return [
            item for slot, item in gear if slot and warning(s, item, season) == "hot"
        ][:1]
    slots = {slot for slot, _ in gear}
    result = []
    if season == "зима" and "верхняя" not in slots:
        result.append(labels["no_coat"])
    for slot, item in gear:
        if not slot or tier(s, item) != "warm":
            continue
        if (
            slot == "обувь"
            and _SHOES.search(item)
            or season in ("зима", "осень")
            and "чулки" not in slots
            and _LIGHT.search(item)
        ):
            result.append(item)
    return result[:3]


def describe(s, season, items, labels):
    if not items:
        return ""
    return labels["heat" if season == "лето" else "chill"].format(
        hero=s["name"], season=labels[season], items=", ".join(items)
    )


def explain(s, status, labels):
    season = status["season"]
    message = describe(s, season, issues(s, season, labels), labels)
    if message:
        status["outfit_weather"] = message
    return message


def _adjust(s, **changes):
    if daily.enabled(s, "needs"):
        for key, amount in changes.items():
            value = s["needs"][key] + amount
            if value >= 100:
                daily.set_need(s, key, 100)
            else:
                s["needs"][key] = value


def tick(party, start, labels):
    s, now = party.state, party.total()
    if now <= start:
        return []
    season = weather.season_for_day(party, party.day)
    notes = []
    if daily.enabled(s, "seasonal") and season != weather.season_for_day(
        party, start // 1440 + 1
    ):
        notes.append(labels["changed"].format(season=labels[season]))
    if sheltered(s):
        return notes
    ledger, who = party.world(), s["name"]
    bad = issues(s, season, labels)
    hot = season == "лето"
    if bad:
        stamps = ledger.get(REMINDER, {})
        previous = stamps.get(who)
        if type(previous) is not int or not 0 <= now - previous < INTERVAL:
            ledger[REMINDER] = {**stamps, who: now}
            if hot:
                _adjust(s, усталость=3, жажда=3)
            else:
                _adjust(s, стресс=2)
            notes.append(describe(s, season, bad, labels))
    if not _OPEN.search(s["location"]) or not daily.enabled(s, "seasons"):
        return notes
    days = ledger.get(PRESSURE, {})
    if days.get(who) == party.day:
        return notes
    sky = weather.weather_of(party, party.day)
    heat = re.search("жар|зной|душно", sky)
    frost = re.search("мороз|холод|метель", sky)
    if not (heat or frost) or bad and (hot == bool(heat)):
        return notes
    ledger[PRESSURE] = {**days, who: party.day}
    if heat:
        _adjust(s, усталость=3)
    else:
        _adjust(s, стресс=2)
    notes.append(who + " · " + labels["sun" if heat else "frost"])
    return notes


CODES = dict(zip(("winter", "spring", "summer", "autumn"), SEASONS, strict=True))


def control(party, labels):
    current = weather.season_for_day(party, party.day)
    manual = party.world().get(OVERRIDE)
    choices = [
        {"key": key, "label": labels[value]}
        for key, value in CODES.items()
        if value != manual
    ]
    if manual:
        choices.append({"key": "calendar", "label": labels["calendar"]})
    return {"current": labels[current], "options": choices, "title": labels["season"]}


def set_season(party, value, labels):
    if party.state.get("initiative") or not isinstance(value, str):
        raise ValueError("invalid season")
    world = party.world()
    if value == "calendar" and OVERRIDE in world:
        del world[OVERRIDE]
    elif value in CODES and world.get(OVERRIDE) != CODES[value]:
        world[OVERRIDE] = CODES[value]
    else:
        raise ValueError("invalid season")
    return labels["season"] + " · " + control(party, labels)["current"]


def restore(s, world):
    """Import clock metadata only for the members of the saved party."""
    ledger = s["ledger"]
    if world.get(OVERRIDE) in SEASONS:
        ledger[OVERRIDE] = world[OVERRIDE]
    names = {s["name"], *s.get("heroes", {})}
    now = s["hour"] * 60 + s.get("minute", 0)
    for key, limit in ((REMINDER, now), (PRESSURE, now // 1440 + 1)):
        data = world.get(key, {})
        if key == PRESSURE and type(data) is int:
            data = dict.fromkeys(names, data)
        if not isinstance(data, dict):
            continue
        times = {}
        for who in names:
            stamp = data.get(who, data.get("в") if key == REMINDER else None)
            if type(stamp) is int and 0 <= stamp <= limit:
                times[who] = stamp
        if times:
            ledger[key] = times
    off = world.get("системы_выкл")
    if isinstance(off, list):
        disabled = [key for key in ("seasonal", "seasons") if key in off]
        if disabled:
            s["disabled"] = sorted(set(s.get("disabled", ())).union(disabled))


def _plan(s, hero, season, remove_only):
    from . import wardrobe as w

    gear = hero.get("gear", {})
    worn = w.clothes(s, hero)
    available = [*w.carried(s, hero), *(hero.get("stash", []) if w.near(s) else [])]
    wrong = [
        item
        for item in worn
        if warning(s, item, season)
        and (season in ("зима", "лето") or _SHOES.search(item) or _LIGHT.search(item))
    ]
    if remove_only:
        return [], wrong if season == "лето" else []
    desired = []
    summer = season == "лето"
    order = (
        ("warm", "mid", "")
        if summer
        else ("cold", "mid", "")
        if season == "зима"
        else ("mid", "cold", "")
    )

    def pick(kind):
        for tag in order:
            for item in available:
                if (
                    category(s, item) == kind
                    and tier(s, item) == tag
                    and not w.locked(s, item)
                    and not warning(s, item, season)
                    and (w.slot(s, item) not in gear or gear[w.slot(s, item)] in wrong)
                ):
                    return item
        return ""

    current = {category(s, v): v for v in gear.values()}
    for kind in ("верхняя", "обувь", "чулки"):
        old = current.get(kind)
        if old and (old not in wrong or old not in worn):
            continue
        if kind == "верхняя" and summer:
            continue
        if kind == "чулки" and not (
            season in ("зима", "осень") and any(_LIGHT.search(i) for i in worn)
        ):
            continue
        item = pick(kind)
        if item:
            desired.append(item)
    remove = [
        i
        for i in wrong
        if (summer and category(s, i) in ("верхняя", "аксессуар", "чулки"))
        or any(category(s, i) == category(s, item) for item in desired)
    ]
    return desired, remove


def apply(s, hero, season, op):
    from . import wardrobe as w

    if not daily.enabled(s, "seasonal") or op not in ("weather_wear", "weather_remove"):
        raise ValueError("invalid outfit operation")
    desired, remove = _plan(s, hero, season, op == "weather_remove")
    if not (desired or remove):
        raise ValueError("no suitable changes")
    for item in remove:
        w.change(s, hero, [], remove=item)
    if desired:
        w.change(s, hero, desired)
    return [*("− " + i for i in remove), *("+ " + i for i in desired)]


def report(s, hero, labels, skies):
    season = s.get("simulation", {}).get("season")
    if season not in SEASONS or not daily.enabled(s, "seasonal"):
        return {}
    note = s["simulation"].get("outfit_weather")
    sky = s["simulation"].get("weather", "")
    parts = [note or labels[season], skies.get(sky, sky)]
    if not note:
        parts.extend(
            item for item in hero.get("gear", {}).values() if warning(s, item, season)
        )
    actions = []
    if not s.get("initiative") and not s.get("ended") and hero.get("hp", 0) > 0:
        for op in ("weather_remove", "weather_wear"):
            # Preview against the same capacity, ownership and equipment checks as the action.
            try:
                scratch = {
                    k: hero[k].copy()
                    for k in ("gear", "bag", "stash", "from_closet")
                    if k in hero
                }
                scratch.setdefault("bag", {})
                changes = apply(
                    dict(s, things=dict(s.get("things", {}))), scratch, season, op
                )
            except ValueError:
                continue
            summary = ", ".join(changes)
            if not any(row["changes"] == summary for row in actions):
                actions.append({"op": op, "label": labels[op], "changes": summary})
    return {"summary": " · ".join(filter(None, parts)), "actions": actions}
