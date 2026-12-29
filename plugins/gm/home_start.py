"""Build a personal floor plan from the opening and the player's own character sheet."""

import re

from . import barter, daily, housing

AWAY = re.compile(
    r"нет (?:своей )?квартиры|не (?:живу|жив[её]т|снимаю|арендую)\b|"
    r"(?:don['’]t|doesn['’]t|do not|does not) (?:own|live|rent)\b|nowhere to live|"
    r"住んでいない|不住在|没有房子|"
    r"бездомн|бродяж|в бегах|скита|кочев|в плену|похищен|в тюрьм|странству|"
    r"в походе|на корабле|в казарм|в монастыр|нет (?:своего )?(?:дома|жилья)|"
    r"без (?:дома|жилья)|жив[её]т? в (?:гостинице|отеле|хостеле)|живу в (?:гостинице|отеле|хостеле)|"
    r"\b(?:homeless|no (?:permanent )?home|without a home|on the run|in prison|nomad|"
    r"(?:living|staying|lives?) in (?:a |an )?(?:hotel|hostel))\b|"
    r"住む家がない|家がない|ホームレス|逃亡中|旅の途中|无家可归|没有住处|流浪|在逃"
)
TEMPORARY = re.compile(
    r"дом (?:культуры|творчества|офицеров|музыки)|родильный дом|торговый дом|"
    r"opera house|house of |coffee house|court house|office building|"
    r"гостиниц|отел[ьяеи]|хостел|камер[ае]|тюрьм|казарм|коридор больниц|"
    r"\b(?:hotel|hostel|prison|barracks|hospital|motel|meeting room|waiting room)\b|"
    r"ホテル|旅館|監獄|酒店|宾馆|监狱"
)
ROOM = re.compile(
    r"^(?:\S+\s+){0,2}(?:комнат[аыеу]|спальн[яеию]|кухн[яеию]|ванн[а-я]+|гостиная|кабинет|"
    r"детская|прихожая|мансарда|room|bedroom|kitchen|bathroom|study|living room|hallway)\b|"
    r"部屋|自室|寝室|台所|居間|浴室|卧室|房间|厨房|客厅|书房"
)
BUILDINGS = {
    "penthouse": r"пентхаус|\bpenthouse\b|ペントハウス|顶层公寓",
    "mansion": r"особня|усадьб|поместь|\b(?:mansion|manor)\b|屋敷|豪邸|豪宅",
    "dorm": r"общежити|\bdorm(?:itory)?\b|学生寮|宿舍",
    "cottage": r"коттедж|\bдач[аеиу]\b|\bферм[аеуы]\b|\b(?:cottage|farmhouse)\b|別荘|乡间小屋",
    "loft": r"лофт|\bloft\b|ロフト|阁楼",
    "flat": r"квартир|однушк|двушк|апартамент|\b(?:apartment|flat|condo)\b|マンション|アパート|公寓",
    "house": r"\bдом(?:а|е|ик\w*)?\b|хижин|изб[аеуы]|\b(?:home|house|cabin)\b|自宅|一軒家|家屋|房子|住宅",
}
TYPES = {k: re.compile(v) for k, v in BUILDINGS.items()}
LIVES = re.compile(
    r"\b(?:жив[её]т|живу|прожива\w*)\s+(?:одн\w*|здесь|там|в|на|с)\b|"
    r"\b(?:lives?|living) (?:alone|in|at|here|with|by)\b|住んで|一人暮らし|住在|独居"
)
LEASE = re.compile(
    r"\b(?:снима\w*|аренду\w*|съ[её]мн\w*)\s+(?:\w+\s+){0,2}(?:комнат|квартир|однушк|дом|особня|жиль|лофт|коттедж)|"
    r"\brent(?:s|ing|ed)?\s+(?:\w+\s+){0,2}(?:flat|room|loft|house|home|cottage|apartment)\b|賃貸|租房"
)
OWN = re.compile(
    r"\b(?:сво[йяюеё]\w*|собственн\w*|купил\w*|унаследова\w*)\s+(?:\w+\s+)?"
    r"(?:дом\b|доме\b|домик|квартир|однушк|особня|пентхаус|ферм|усадьб|дач|коттедж|жиль)|"
    r"\b(?:own(?:s|ed)?|inherited|bought)\s+(?:(?:a|an|the|my|his|her|their)\s+)?(?:\w+\s+)?"
    r"(?:house|home|apartment|flat|loft|mansion|cottage|penthouse|farmhouse)\b|"
    r"自分の(?:家|マンション|アパート)|持ち家|自己的(?:房子|公寓|家)|自有住房"
)
CENTRE = re.compile(
    r"центр|сибуя|сибуе|синдзюку|гангнам|арбат|downtown|city cent(?:re|er)|渋谷|都心|市中心"
)
SUBURB = re.compile(
    r"пригород|коттедж|загород|ферм|деревн|пос[её]лок|suburb|cottage|farmhouse|郊外|郊区"
)
RICH = re.compile(
    r"роскош|элитн|богат|миллион|апартамент|популярн\w* стример|luxury|wealthy|豪華|豪华"
)
POOR = re.compile(r"однушк|каморк|бедн|нищ|коммуналк|\bpoor\b|貧し|贫穷")
MODERN = {"современность", "будущее", "modern", "future", "現代", "未来", "现代"}


def seed(party, actor, lines, *, opening=False, idea=""):
    s = party.state
    if actor.get("home") or actor.get("dead") or not daily.enabled(s, "housing"):
        return
    bio = " ".join((actor.get("backstory", ""), actor.get("role", "")))
    if opening:
        facts = (r["note"] for r in s.get("notes", []))
        bio = " ".join([bio, idea, s["premise"], *facts])
    bio = bio.casefold()
    here = s["location"]
    start = (
        here.casefold()
        if opening and len(here) <= 80 and not set(here) & {",", "|"}
        else ""
    )
    if AWAY.search(bio) or AWAY.search(start):
        return
    if TEMPORARY.search(start):
        if not OWN.search(bio):
            return
        start = ""
    text = start + "\n" + bio
    owned = bool(OWN.search(bio) or OWN.search(start))
    building = next((key for key, rx in TYPES.items() if rx.search(text)), "")
    room = bool(ROOM.search(start) and len(here) <= 48)
    address = any(rx.search(start) for rx in TYPES.values()) and not room
    modern = opening and not barter.active(s) and s.get("era", "").casefold() in MODERN
    explicit = owned or address or LEASE.search(bio) or (LIVES.search(bio) and building)
    if not explicit and (
        party.era() in ("фэнтези", "старина")
        or not (modern or room or LIVES.search(bio))
    ):
        return
    grade = 3
    if building in ("mansion", "penthouse"):
        grade = 5
    elif RICH.search(text):
        grade = 4
    elif building == "dorm" or POOR.search(text):
        grade = 2
    district = (
        "центр"
        if CENTRE.search(text)
        else "пригород"
        if SUBURB.search(text)
        else "спальный"
    )
    labels = lines["residence"]["buildings"]
    kind = building or (
        "flat" if party.era() in ("современность", "будущее") else "house"
    )
    place = here if address else labels[kind]
    if not opening or (not address and (place == here or place in s.get("map", {}))):
        place += " · " + actor["name"]
    if "|" in place or "," in place:
        return
    rooms = [here] if room else []
    initial = lines["_room_aliases"].get(start) if room else None
    rooms.extend(k for k in housing.PLAN_BY_CLASS[grade - 1] if k != initial)
    actor["home"] = {
        "place": place,
        "grade": grade,
        "district": district,
        "weekly": 0 if owned or barter.active(s) else housing._price(district, grade - 1, s),
        "due": party.day + 7,
        "event_at": party.total(),
        "rooms": {k: {} for k in rooms},
        "standard_rooms": True,
        "initial_room": here if room else "",
    }
    housing.link_plan(s, actor["home"], housing.plan(actor["home"], lines)["rooms"])


def destination(s, dest, lines):
    """Resolve a room name only when the party is inside the acting hero's home."""
    home = s.get("home")
    if not home or not home.get("floor") or not housing.contains(home, s["location"]):
        return dest
    if not daily.enabled(s, "housing"):
        return dest
    folded = dest.casefold()
    addresses = [home["place"], *home["floor"].values()]
    for address in addresses:
        if address.casefold() == folded:
            return address
    if dest in s.get("map", {}) or dest in s.get("places", []):
        return dest
    aliases = lines["_room_aliases"]
    want = aliases.get(folded, folded)
    for key, address in home["floor"].items():
        if want == aliases.get(key.casefold(), key.casefold()):
            return address
    if (
        folded in aliases
        or ROOM.search(folded)
        or folded.startswith(home["place"].casefold() + " · ")
    ):
        raise ValueError("no such room on the floor plan")
    return dest
