"""Link a hero's audience to fan meetings, city standing and shared press reports."""

import random
from bisect import bisect_right

from . import bank, barter, circles, daily, economy, knowledge, rumors

FLOORS = (0, 0, 30, 400, 3000)
THRESHOLDS = (500, 5000, 50000, 250000)
PRESS = ("praise", "critical")
MEETINGS = (
    "провожу фан-встречу",
    "раздаю автографы",
    "hold a fan meeting",
    "sign autographs",
    "ファンミーティングを開く",
    "举办粉丝见面会",
)


def tier(channel):
    return bisect_right(THRESHOLDS, channel.get("followers", 0))


def account(hero):
    return hero.setdefault(
        "channel", {"followers": 0, "sessions": 0, "earned": 0, "gear": {}}
    )


def rank(s, channel):
    city = circles.snapshot(s)["standing"].get("town", 0)
    return max(tier(channel), 3 if city <= -70 else 2 if city <= -40 else 0)


def seed(s, channel):
    floor = FLOORS[rank(s, channel)]
    if floor and not channel.get("fans"):
        channel["fans"] = max(floor, min(20000, channel["followers"] // 100))


def grow(s, channel, amount):
    if amount > 0:
        channel["fans"] = max(FLOORS[rank(s, channel)], channel.get("fans", 0) + amount)


def price(s, amount):
    unit = s.get("economy", {}).get("unit")
    if (
        unit == "CR"
        or not unit
        and s.get("era", "").casefold() in {"future", "будущее", "未来"}
    ):
        return amount * 10
    return economy.price(s, amount)


def income(s, channel):
    return economy.rounded(price(s, min(5000, channel.get("fans", 0) * 5)))


def actions(party):
    s = party.state
    ch = s.get("channel", {})
    if ch.get("live"):
        return []
    items = []
    if (
        ch.get("fans", 0) >= 50
        and not barter.active(s)
        and ch.get("meet_day") != party.day
    ):
        items.append("meetup")
    if ch.get("interview_day") != party.day:
        items.append("interview")
    return items


def preview(s, channel, labels):
    return labels["collected"].format(
        n=channel["fans"], amount=economy.label(s, str(income(s, channel)))
    )


def meet(party, labels):
    s = party.state
    ch = s["channel"]
    ch["meetings"] = ch.get("meetings", 0) + 1
    ch["meet_day"] = party.day
    total = income(s, ch)
    s["coins"] += total
    bank.entry(party, labels["meetup"], total)
    return preview(s, ch, labels)


def shift(party, delta):
    scores = party.world().setdefault(circles.SCORES, {})
    before = scores.get("город", 0)
    scores["город"] = max(-100, min(100, before + delta))
    return scores["город"] - before


def interview(party, topic, labels):
    s = party.state
    ch = account(s)
    ch["interview_day"] = party.day
    ch["followers"] += 400
    notes = [labels["interviewed"].format(topic=topic)]
    if daily.enabled(s, "reputation"):
        notes.append(labels["town"].format(n=shift(party, 5)))
        for row in s.get("press", ()):
            if row["hero"] == s["name"] and row["critical"] and "closed" not in row:
                row["closed"] = party.day
                notes.append(labels["answered"].format(title=row["headline"]))
                break
    return " · ".join(notes)


def scandal(party, hero, headline, kind):
    ch = account(hero)
    ch["scandals"] = min(3, ch.get("scandals", 0) + 1)
    ch["scandal_day"] = party.day
    if not any(ch.get(k) for k in ("followers", "posts", "sessions", "live")):
        ch["followers"] = 150
    rumors.record(party, hero["name"], headline, kind=kind)


def article(party, hero, headline, fact, critical, labels):
    s = party.state
    ch = account(hero)
    row = {
        "day": party.day,
        "headline": headline,
        "fact": fact,
        "critical": critical,
        "hero": hero["name"],
    }
    s["press"] = [*s.get("press", ()), row][-8:]
    source = labels["critical" if critical else "praise"] + " · " + headline
    contacts = [name for name, npc in s["npcs"].items() if not npc.get("dead")][:100]
    learned = sum(
        knowledge.learn(party, name, fact, source, 3 if critical else 2)
        for name in contacts
    )
    delta = shift(party, -6 if critical else 3)
    if critical:
        scandal(party, hero, headline, "press")
    else:
        ch["followers"] += 250
    return " · ".join(
        [source, labels["readers"].format(n=learned), labels["town"].format(n=delta)]
    )


def tick(party, start, labels):
    if start // 1440 + 1 >= party.day:
        return []
    s = party.state
    news = []
    for hero in (s, *s.get("heroes", {}).values()):
        if hero.get("dead"):
            continue
        ch = hero.get("channel", {})
        level = rank(s, ch)
        floor = FLOORS[level]
        if ch.get("fans", 0) < floor:
            ch = account(hero)
            grow(s, ch, max(3, floor // 30))
            news.append(hero["name"] + " · " + labels["growth"].format(n=ch["fans"]))
        if not daily.enabled(s, "reputation") or not ch.get("scandals"):
            continue
        elapsed = max(0, party.day - ch["scandal_day"]) // 3
        if elapsed:
            ch["scandals"] = max(0, ch["scandals"] - elapsed)
            ch["scandal_day"] += 3 * elapsed
        if (
            level < 2
            or not ch["scandals"]
            or (s.get("press") and s["press"][-1]["day"] >= party.day)
        ):
            continue
        if random.Random(f"press:{party.key}:{party.day - 1}").randint(1, 2) == 1:
            title = labels["tabloid"].format(hero=hero["name"])[:80]
            fact = labels["controversy"].format(hero=hero["name"])[:120]
            news.append(article(party, hero, title, fact, True, labels))
    return news


def summary(party, labels):
    s = party.state
    ch = s.get("channel", {})
    lines = []
    if ch.get("fans"):
        lines.append(labels["club"].format(n=ch["fans"], count=ch.get("meetings", 0)))
    if 0 < ch.get("fans", 0) < 50 and not barter.active(s):
        lines.append(labels["minimum"])
    if not daily.enabled(s, "reputation"):
        return lines
    if rank(s, ch) > tier(ch):
        lines.append(labels["notoriety"].format(rank=rank(s, ch)))
    for row in s.get("press", ())[-1:]:
        tag = labels["answered" if "closed" in row else "headline"]
        lines.append(tag.format(title=row["headline"]))
    return lines


def archive(s, labels):
    if not daily.enabled(s, "reputation"):
        return []
    rows = []
    for item in reversed(s.get("press", ())):
        tone = labels["critical" if item["critical"] else "praise"]
        head = " · ".join([labels["day"].format(n=item["day"]), item["hero"], tone])
        title = (
            labels["answered"].format(title=item["headline"])
            if "closed" in item
            else item["headline"]
        )
        rows.append(
            "\n".join(
                [head, title]
                + ([item["fact"]] if item["headline"] != item["fact"] else [])
            )
        )
    return rows
