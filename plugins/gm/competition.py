"""Resolve fictional channel rivalries and unverified tips on the party board."""

import random
import re

from . import daily, hero_habits, investigation, knowledge, publicity

INSTANT = {"challenge", "collab", "leave_race", "photo"}
PRIVATE = re.compile(
    r"спальн|дома\b|кабинет|ванн|душев|подвал|лаборатор|палат[аеуы]?\b|кают|комнат|"
    r"бункер|гараж|номер (?:отел|гостиниц)|гостиничн\w* номер|больниц|тюрьм|камер[аеуы]\b|"
    r"операционн|процедурн|подпольн|будуар|квартир|клиник|"
    r"\b(?:home|house|apartment|hospital|clinic|ward|office|cell|jail|prison|hotel|"
    r"garage|lab|laboratory|cabin|cellar|basement|bunker|shower|bath|\w*room)\b|"
    r"自宅|部屋|浴室|卧室|寝室|房间|客房|酒店|ホテル|病院|医院|病房|病室|診療|"
    r"监狱|刑務所|牢房|地下室|実験室|实验室|办公室|個室|自家|家里|公寓|宿舎",
    re.I,
)
TARGETS = {
    "challenge": re.compile(
        r"(?:(?:пост|видео|выпад) против |post against |hate post against |批判投稿：|发文批评)(.+)",
        re.I,
    ),
    "collab": re.compile(
        r"(?:совместн\w+ (?:фото|пост|эфир) с |joint (?:photo|post|stream) with |共同投稿：|合作发文：)(.+)",
        re.I,
    ),
}


def public_place(s):
    place = s.get("location", "").strip()
    return bool(
        place
        and not PRIVATE.search(place)
        and not any(
            hero_habits.at_home(hero, place)
            for hero in (s, *s.get("heroes", {}).values())
        )
    )


def actions(party):
    s = party.state
    ch = s.get("channel", {})
    if ch.get("live"):
        return []
    items = []
    if (
        daily.enabled(s, "reputation")
        and publicity.rank(s, ch) >= 2
        and s.get("photo_day") != party.day
        and public_place(s)
    ):
        items.append("photo")
    race = ch.get("rival")
    if not race:
        return [*items, "rival"]
    if not s["npcs"].get(race["name"], {"dead": True}).get("dead"):
        if race.get("hit_day") != party.day and race["war"] < 3:
            items.append("challenge")
        if race["war"]:
            items.append("collab")
    return [*items, "leave_race"]


def summary(ch, labels):
    r = ch["rival"]
    return labels["race"].format(
        name=r["name"],
        n=r["followers"],
        gap=ch["followers"] - r["followers"],
        war=r["war"],
    )


def enter(party, raw, labels):
    from .table import name

    s = party.state
    known = knowledge.roster(s["npcs"])
    heroes = knowledge.roster((s["name"], *s.get("heroes", {})))
    if raw == "*":
        free = [
            n for n in labels["names"] if knowledge.roster_key(n) not in known | heroes
        ]
        if not free:
            raise ValueError("no free name")
        raw = random.Random(f"{party.key}:{s['name']}:соперница").choice(free)
    who = name(" ".join(raw.split()), 40)
    key = knowledge.roster_key(who)
    if key in heroes or not re.fullmatch(r"[^\W\d_][\w ’'·.-]*", who):
        raise ValueError("invalid rival")
    if key in known:
        who = known[key]
        if not who or s["npcs"][who].get("dead"):
            raise ValueError("ambiguous or inactive rival")
    else:
        s["npcs"][who] = {
            "motive": labels["motive"],
            "role": labels["creator"],
            "location": s["location"],
            "trust": -1.5,
            "details": {"возраст": "25"},
        }
    ch = publicity.account(s)
    ch["rival"] = {
        "name": who,
        "followers": max(500, int(ch["followers"] * 1.15)),
        "war": 0,
        "since": party.total(),
    }
    return summary(ch, labels)


def preview(party, kind, labels):
    s = party.state
    if kind == "photo":
        return labels["photo_detail"].format(hero=s["name"], place=s["location"])
    return labels[kind + "_detail"].format(name=s["channel"]["rival"]["name"])


def react(party, kind, name, labels):
    s = party.state
    ch = s.get("channel", {})
    race = ch.get("rival")
    if (
        not race
        or race["name"] != name
        or s["npcs"].get(name, {"dead": True}).get("dead")
    ):
        return ""
    if kind == "challenge":
        if race.get("hit_day") == party.day or race["war"] == 3:
            return ""
        race["hit_day"] = party.day
        race["war"] += 1
    elif race["war"]:
        race["war"] = max(0, race["war"] - 2)
    else:
        return ""
    return "\n" + summary(ch, labels)


def caption_reaction(party, caption, labels):
    s = party.state
    if s.get("channel", {}).get("rival"):
        for kind, pattern in TARGETS.items():
            if match := pattern.fullmatch(caption.rstrip(".!。！")):
                target = knowledge.roster(s["npcs"]).get(knowledge.roster_key(match[1]))
                return react(party, kind, target, labels)
    return ""


def tip(party, hero, kind, fact, source, labels):
    title = (
        labels[kind] + " · " + labels["day"].format(n=party.day) + " · " + hero["name"]
    )
    used = {row["название"].casefold() for row in investigation.items(party)}
    unique = title[:100]
    number = 1
    while unique.casefold() in used:
        number += 1
        unique = f"{title[:93]} · {number}"
    investigation.record_item(party, unique, fact, source, strength=2)


def photograph(party, labels):
    s = party.state
    fact = preview(party, "photo", labels)
    tip(party, s, "photo", fact, labels["photographer"], labels)
    s["photo_day"] = party.day
    return fact


def leak(party, hero, labels, rng):
    s = party.state
    ch = hero["channel"]
    source = ch["rival"]["name"]
    fact = labels["leak_detail"].format(name=source, hero=hero["name"])
    tip(party, hero, "leak", fact, source, labels)
    publicity.scandal(party, hero, fact[:160], "rival")
    ch["posts"] = [
        *ch.get("posts", ()),
        {"kind": "post", "caption": fact, "day": party.day, "likes": 0},
    ][-10:]
    contacts = [k for k, n in s["npcs"].items() if k != source and not n.get("dead")][
        :50
    ]
    near = [npc.name for npc in party.near_npcs() if npc.name in contacts][:3]
    for who in dict.fromkeys(near + rng.sample(contacts, min(2, len(contacts)))):
        knowledge.learn(party, who, fact, source, 2)
    return fact


def tick(party, start, labels):
    if start // 1440 + 1 >= party.day:
        return []
    s = party.state
    news = []
    for hero in (s, *s.get("heroes", {}).values()):
        ch = hero.get("channel", {})
        r = ch.get("rival")
        if (
            not r
            or hero.get("dead")
            or s["npcs"].get(r["name"], {"dead": True}).get("dead")
        ):
            continue
        rng = random.Random(f"rivals:{party.key}:{party.day - 1}")
        war = r["war"]
        r["followers"] += max(1, r["followers"] // (100 - war * 20)) + rng.randint(
            0, 40 + war * 60
        )
        before = r.get("gap", 0)
        gap = r["gap"] = ch["followers"] - r["followers"]
        if before >= 0 > gap or before <= 0 < gap:
            news.append(
                labels["ahead"].format(
                    name=r["name"] if gap < 0 else hero["name"],
                    other=hero["name"] if gap < 0 else r["name"],
                    n=abs(gap),
                )
            )
        if war >= 2 and daily.enabled(s, "reputation") and rng.randint(1, 2) == 1:
            news.append(leak(party, hero, labels, rng))
    return news
