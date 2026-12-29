"""Resolve a fictional hero's publications, shared audience and account milestones."""

import re
import zlib
from hashlib import blake2s

from . import barter, competition, daily, knowledge, publicity, rumors
from .publicity import tier as tier

START = 150


def enabled(party):
    s = party.state
    return (
        bool(s.get("era") or s.get("economy"))
        and party.era() in ("современность", "будущее")
        and daily.enabled(s, "social")
    )


def upcoming(channel, day):
    event = channel.get("announcement")
    if not event or not 0 <= day - event["day"] <= 1:
        return 0
    return event["likes"] // 4


def milestone(party, before, labels):
    rank = tier(party.state.get("channel", {}))
    if enabled(party) and rank > before:
        return [labels["promoted"].format(tier=labels["tiers"][rank])]
    return []


def add(channel, amount):
    channel["followers"] = max(0, channel.get("followers", 0) + amount)


def score(key, day, caption, followers, fame):
    seed = f"{key}|{day}|{caption}"
    luck = (zlib.crc32(seed.encode()) % 60) / 100 + 0.7
    likes = max(0, int((followers * 0.08 + 15 + fame * 2) * luck))
    viral = zlib.crc32(("вирус|" + seed).encode()) % 1000 < 45
    if viral:
        likes *= 5 + zlib.crc32(caption.encode()) % 8
    return likes, viral


def record(channel, item):
    channel["posts"] = [*channel.get("posts", ()), item][-10:]


def publish(party, kind, caption):
    s = party.state
    channel = publicity.account(s)
    if not any(channel.get(k) for k in ("followers", "posts", "sessions", "live")):
        channel["followers"] = START
    likes, viral = score(
        party.key, party.day, caption, channel["followers"], s.get("fame", 0)
    )
    post = {
        "kind": kind,
        "day": party.day,
        "caption": caption,
        "likes": likes,
        "viral": viral,
    }
    record(channel, post)
    if kind == "announce":
        channel["announcement"] = {"day": party.day, "likes": likes}
    add(channel, likes // 8)
    if likes >= 800:
        s["fame"] = s.get("fame", 0) + 1
    return post


def offer(party, kind):
    s = party.state
    value = (party.key, s["created_at"], s["name"], s["turn"], kind)
    return "social " + blake2s(repr(value).encode(), digest_size=12).hexdigest()


def kinds(party):
    s = party.state
    if not daily.enabled(s, "broadcasts") or barter.active(s):
        return ["post", *publicity.actions(party), *competition.actions(party)]
    air = s.get("channel", {}).get("live")
    if air:
        return ["post"] if air.get("guest") else ["post", "guest"]
    return ["post", "announce", *publicity.actions(party), *competition.actions(party)]


def guest(party, name, labels):
    s = party.state
    air = s["channel"]["live"]
    who = knowledge.roster(s["npcs"]).get(knowledge.roster_key(name))
    npc = s["npcs"].get(who)
    if not npc or npc.get("dead"):
        raise ValueError("missing guest")
    age = str(npc.get("details", {}).get("возраст", "")).strip()
    years = re.fullmatch(
        r"([0-9]{1,3})(?: *(?:лет|года?|years?(?: old)?|歳|岁))?", age, re.I
    )
    if not years or int(years[1]) < 18:
        raise ValueError("adult guest required")
    air["guest"] = who
    air["online"] = air["online"] * 3 // 2
    air["peak"] = max(air["peak"], air["online"])
    air["mood"] = min(100, air["mood"] + 15)
    s["fame"] = s.get("fame", 0) + 2
    text = labels["together"].format(host=s["name"], guest=who)
    if daily.enabled(s, "reputation"):
        rumors.record(party, s["name"], text[:160], partner=who, kind="stream")
    return text + competition.react(party, "collab", who, labels)


def entry(item, labels):
    if item["kind"] == "stream":
        return (
            labels["day"].format(n=item["day"])
            + " · "
            + labels["stream"].format(n=item["number"], online=item["online"])
        )
    text = labels[item["kind"] + "_noun"] + "\n" + item["caption"]
    text += "\n" + labels["likes"].format(n=item["likes"])
    if item.get("viral"):
        text += " · " + labels["viral"]
    if item["likes"] >= 800:
        text += " · " + labels["famous"]
    return labels["day"].format(n=item["day"]) + " · " + text


def scene(party, labels):
    channel = party.state.get("channel", {})
    if not enabled(party) or not channel and not party.state.get("press"):
        return {}
    return {
        "tier": labels["tiers"][tier(channel)],
        "followers": channel.get("followers", 0),
        **(
            {"rival": competition.summary(channel, labels)}
            if channel.get("rival")
            else {}
        ),
        "fans": channel.get("fans", 0),
        "meetings": channel.get("meetings", 0),
        **({"latest": channel["posts"][-1]} if channel.get("posts") else {}),
        **(
            {"headline": party.state["press"][-1]["headline"]}
            if party.state.get("press") and daily.enabled(party.state, "reputation")
            else {}
        ),
    }


def card(party, labels, can_act):
    s = party.state
    channel = s.get("channel", {})
    if not enabled(party) or not (channel or s.get("press") or can_act):
        return {}
    summary = [
        labels["stats"].format(
            tier=labels["tiers"][tier(channel)],
            n=channel.get("followers", 0),
            fame=s.get("fame", 0),
        )
    ]
    summary.extend(publicity.summary(party, labels))
    if channel.get("rival"):
        summary.append(competition.summary(channel, labels))
    if "announce" in kinds(party) and (extra := upcoming(channel, party.day)):
        summary.append(labels["extra"].format(n=extra))
    if who := channel.get("live", {}).get("guest"):
        summary.append(labels["guest_name"].format(guest=who))
    return {
        "title": labels["title"],
        "summary": "\n".join(summary),
        "press": labels["archive"],
        "rivalry": labels["rivalry"],
        "articles": publicity.archive(s, labels),
        "offers": {
            key: {
                "label": labels[key],
                "hint": labels.get(key + "_hint", labels["hint"]),
                **(
                    {
                        "instant": True,
                        "detail": publicity.preview(s, channel, labels)
                        if key == "meetup"
                        else competition.preview(party, key, labels),
                    }
                    if key in INSTANT
                    else {}
                ),
                "command": offer(party, key),
            }
            for key in kinds(party)
            if can_act
        },
        "hint": labels["hint"],
        "confirm": labels["confirm"],
        "feed": [entry(item, labels) for item in reversed(channel.get("posts", ()))],
    }


INSTANT = competition.INSTANT | {"meetup"}


def select(party, command, value):
    if value == "":
        for key in kinds(party):
            if key in INSTANT and command == offer(party, key):
                return key, ""
    if (
        not isinstance(value, str)
        or not value.isprintable()
        or not 1 <= len(value.strip()) <= 80
    ):
        raise ValueError("invalid social action")
    for kind in kinds(party):
        if kind not in INSTANT and command == offer(party, kind):
            return kind, value.strip()
    raise ValueError("stale publication")


def parse(party, arg):
    token, _, text = arg.partition("|")
    if daily.enabled(party.state, "reputation"):
        for key in publicity.PRESS:
            if "social " + token == offer(party, key):
                title, _, fact = text.partition("|")
                if (
                    not 1 <= len(title.strip()) <= 80
                    or len(fact.strip()) > 120
                    or not text.isprintable()
                    or "|" in fact
                ):
                    raise ValueError("invalid press record")
                return key, text
    return select(party, "social " + token, text)


def perform(party, action, labels):
    kind, caption = action
    if kind == "rival":
        return competition.enter(party, caption, labels)
    if kind == "photo":
        return competition.photograph(party, labels)
    if kind in {"challenge", "collab", "leave_race"}:
        detail = competition.preview(party, kind, labels)
        channel = party.state["channel"]
        if kind == "leave_race":
            del channel["rival"]
            return detail
        post = publish(party, "post", detail)
        return entry(post, labels) + competition.react(
            party, kind, channel["rival"]["name"], labels
        )
    if kind == "guest":
        return guest(party, caption, labels)
    if kind == "meetup":
        return publicity.meet(party, labels)
    if kind == "interview":
        return publicity.interview(party, caption, labels)
    if kind in publicity.PRESS:
        title, _, fact = caption.partition("|")
        return publicity.article(
            party,
            party.state,
            title.strip(),
            fact.strip() or title.strip(),
            kind == "critical",
            labels,
        )
    post = publish(party, kind, caption)
    return entry(post, labels) + (
        competition.caption_reaction(party, caption, labels) if kind == "post" else ""
    )


PREFIXES = {
    "rival": ("соперник", "соперница", "rival", "ライバル", "竞争对手"),
    "interview": ("даю интервью", "give an interview", "取材に答える", "接受采访"),
    "critical": ("разгромная статья", "critical article", "批判記事", "批评报道"),
    "praise": ("хвалебная статья", "positive article", "称賛記事", "正面报道"),
    "post": (
        "публикую пост",
        "выложить пост",
        "publish a post",
        "publish post",
        "投稿する",
        "发布动态",
    ),
    "announce": (
        "анонсирую эфир",
        "анонс стрима",
        "announce a broadcast",
        "announce stream",
        "配信を予告",
        "预告直播",
    ),
    "guest": (
        "приглашаю в эфир",
        "invite to stream",
        "invite a guest",
        "配信に招く",
        "邀请嘉宾",
    ),
}


_POST = re.compile(
    r"(?:(?:я )?(?:выкладываю|публикую) (?P<ru>(?:селфи|фото|снимок|сторис|видео|пост|анонс (?:стрима|эфира))\b.*)"
    r"|I (?:post|publish) (?:a |an |the )?(?P<en>(?:selfie|photo|video|stream announcement)\b.*)"
    r"|(?P<ja>[^。！？]*(?:写真|動画|自撮り|配信予告))を投稿する"
    r"|我发布(?:一张|一段)?(?P<zh>[^。！？]*(?:照片|视频|自拍|直播预告)))",
    re.I,
)
_ANNOUNCE = re.compile(
    r"анонс (?:стрима|эфира)|stream announcement|配信予告|直播预告", re.I
)


def spoken(party, message):
    if not enabled(party):
        return None
    prefix, separator, value = re.match(
        r"^([^:：]*)([:：]?)(.*)$", message, re.S
    ).groups()
    if "meetup" in kinds(party) and message.strip().casefold() in publicity.MEETINGS:
        return offer(party, "meetup")
    if "photo" in kinds(party) and message.strip().casefold() in (
        "снимок папарацци",
        "paparazzi photo",
        "パパラッチ写真",
        "狗仔偷拍",
    ):
        return offer(party, "photo")
    if separator:
        press = publicity.PRESS if daily.enabled(party.state, "reputation") else ()
        for key in (*kinds(party), *press):
            if prefix.strip().casefold() in PREFIXES.get(key, ()):
                return offer(party, key) + "|" + value.strip()
    if any(
        mark in message
        for mark in ("?", "？", "\n", "«", "»", '"', "“", "”", "「", "」")
    ):
        return None
    match = _POST.fullmatch(message.strip().rstrip(".。!！"))
    if match:
        caption = match[match.lastgroup].strip()
        if len(caption) <= 80:
            kind = (
                "announce"
                if _ANNOUNCE.search(caption) and "announce" in kinds(party)
                else "post"
            )
            return offer(party, kind) + "|" + caption
    return None
