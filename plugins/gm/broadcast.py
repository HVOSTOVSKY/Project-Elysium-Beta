"""Run fictional broadcasts on the campaign clock. All payments use the hero's wallet."""

import math
import random
import re
from hashlib import blake2s

from . import bank, barter, daily, economy, feed, housing, publicity, world_events
from .publicity import price as price

SLOTS = {
    "camera": (40, 350, 1200),
    "mic": (25, 120, 450),
    "light": (30, 150, 400),
    "pc": (150, 800, 2500),
    "link": (20, 80, 200),
    "set": (60, 300, 900),
    "overlay": (30, 150, 600),
    "mods": (0, 100, 400),
}
TASKS = ("day", "outfit", "dance")
INTERACTIONS = ("chat", "thank", "play", "task")
EVENTS = ("gift", "heart", "raid", "heckle", "request", "clip")
SIGNS = (
    (
        6,
        re.compile(
            r"донат|зачитыва|благодар\w* за подарок|\b(tip|donation)s?\b|投げ銭|打赏",
            re.I,
        ),
    ),
    (
        4,
        re.compile(
            r"чат|зрител|общаюсь|болтаю|шучу|\b(chat|viewers?)\b|チャット|視聴者|观众|聊天",
            re.I,
        ),
    ),
    (
        2,
        re.compile(
            r"играю|прохожу|босс|танцу|пою|рисую|\b(play|dance|sing|draw)\b|ゲーム|踊る|跳舞|唱歌",
            re.I,
        ),
    ),
)


def enabled(party):
    s = party.state
    return (
        party.era() in ("современность", "будущее")
        and bool(s.get("era") or s.get("economy"))
        and not barter.active(s)
        and daily.enabled(s, "broadcasts")
    )


def studio(s):
    home = s.get("home")
    return bool(
        home
        and home.get("studio")
        and daily.enabled(s, "housing")
        and housing.contains(home, s["location"])
    )


def _rng(party, hero, *parts):
    return random.Random("|".join(map(str, (party.key, hero["name"], *parts))))


def factor(channel, start=False):
    share = sum(channel.get("gear", {}).values()) / (3 * len(SLOTS))
    return round(0.75 + share * 0.75 if start else 1 + share * 0.72, 3)


def audience(party, hero, channel):
    followers = channel.get("followers", 0)
    rng = _rng(party, hero, "старт", followers, party.total())
    own = int(followers * 0.025 * rng.uniform(0.7, 1.3))
    newcomers = int(rng.randint(12, 40) * (1.6 if followers < 500 else 1))
    if feed.enabled(party):
        newcomers += feed.upcoming(channel, party.day)
    if not channel.get("sessions"):
        newcomers *= 2
    raw = max(3, own + newcomers) + min(30, hero.get("fame", 0))
    return max(3, int(raw * factor(channel, True))), newcomers


def _start(party, channel):
    hero = party.state
    number = channel.get("sessions", 0) + 1
    rng = _rng(party, hero, number, "show", party.total())
    online, fresh = audience(party, hero, channel)
    channel.pop("announcement", None)
    task = rng.choice([t for t in TASKS if t != channel.get("previous")])
    if channel.pop("missed", False):
        online = max(3, online - rng.randint(2, 6))
    channel["previous"] = task
    channel["live"] = {
        "number": number,
        "start": party.total(),
        "until": party.total() + rng.randint(120, 240),
        "online": online,
        "fresh": fresh,
        "peak": online,
        "ticks": 0,
        "task": task,
        "mood": max(30, channel.get("mood", 55)),
        "tips": 0,
        "bonus": 0,
    }


def _pay(party, hero, amount, purpose, at=None):
    if amount:
        hero["coins"] += amount
        hero["channel"]["earned"] += amount
        bank.entry(party, purpose, amount, sheet=hero, at=at)


def tick(party, hero, air, mood_gain):
    """Advance the audience once. Return the donation for this turn only."""
    gear = hero["channel"].get("gear", {})
    air["ticks"] += 1
    rng = _rng(party, hero, air["number"], air["ticks"])
    mood = max(
        0, min(100, air["mood"] + mood_gain + max(0, gear.get("mic", 0) - 1) - 2)
    )
    online = max(
        3, int(air["online"] * (1 + (mood - 50) / 800 + rng.uniform(-0.05, 0.08)))
    )
    step = price(party.state, 50)
    payers = int(math.sqrt(online) * (0.2 + mood / 300) + rng.random())
    money = sum(rng.randint(1, 4) for _ in range(payers)) * max(1, step // 10)
    event = rng.choice(EVENTS)
    if event == "heckle" and rng.random() < gear.get("mods", 0) * 0.34:
        event = "gift"
    stability = gear.get("pc", 0) + gear.get("link", 0)
    lag = stability < 3 and rng.random() < 0.08 * (3 - stability)
    if lag:
        online = max(3, int(online * 0.85))
        mood = max(0, mood - 5)
    if event == "raid":
        guests = rng.randint(15, 60) + online // 4
        online += guests
        air["fresh"] += guests
    if event in {"gift", "heart"}:
        money += rng.randint(1, 4) * max(1, step // 4)
        mood = min(100, mood + 3)
    air.update(
        online=online,
        mood=mood,
        peak=max(air["peak"], online),
        event=event,
        lag=lag,
        tips=air["tips"] + money,
    )
    return money


def result(party, hero, air, minute):
    if minute <= air["start"]:
        return 0, 0, 0
    channel = hero["channel"]
    gear = channel.get("gear", {})
    followers = channel["followers"]
    rng = _rng(party, hero, air["number"], "итог")
    hours = max(0.5, (minute - air["start"]) / 60)
    online = max(air["online"], air["peak"] * 2 // 3)
    rate = 0.15 + (0.35 - 0.15) * air["mood"] / 100 + 0.03 * gear.get("overlay", 0)
    growth = int(air["fresh"] * rate * math.sqrt(min(hours, 6))) + min(
        5000, max(3, followers // 25)
    )
    viral = 0
    if rng.random() < 0.06 * (1 + 0.1 * (gear.get("camera", 0) + gear.get("light", 0))):
        share = followers * rng.randint(15, 45) / 100 / (1 + followers / 20000)
        viral = max(rng.randint(80, 400), int(share))
    payout = int(online * hours * price(party.state, 50) / 400)
    return growth + viral, viral, int(payout * factor(channel))


def finish(party, hero, reason, minute, labels):
    channel = hero["channel"]
    air = channel.pop("live")
    growth, viral, payout = result(party, hero, air, minute)
    feed.add(channel, growth)
    if feed.enabled(party):
        feed.record(
            channel,
            {
                "kind": "stream",
                "day": minute // 1440 + 1,
                "number": air["number"],
                "online": air["online"],
            },
        )
    publicity.grow(party.state, channel, growth // 10)
    channel["sessions"] = air["number"]
    channel["missed"] = bool(air.get("task"))
    channel["mood"] = max(0, air["mood"] - (12 if channel["missed"] else 0))
    if viral:
        hero["fame"] = hero.get("fame", 0) + 2
    _pay(party, hero, payout, labels["payout"], at=minute)
    summary = {
        "number": air["number"],
        "reason": reason,
        "peak": air["peak"],
        "growth": growth,
        "viral": viral,
        "income": air["tips"] + air["bonus"] + payout,
        "payout": payout,
        "minute": minute,
    }
    channel["history"] = [*channel.get("history", ()), summary][-12:]
    return (
        hero["name"]
        + " · "
        + labels[reason]
        + " · "
        + labels["summary"].format(**summary)
    )


def expire(party, start, verb, labels, crises):
    if party.total() <= start:
        return []
    s = party.state
    notes = []
    for hero in [s, *s.get("heroes", {}).values()]:
        air = hero.get("channel", {}).get("live")
        if not air:
            continue
        deadline = air["until"] + 180
        if hero is s and verb == "rest":
            notes.append(finish(party, hero, "sleep", start, labels))
            notes.extend(world_events.end_patrol(hero, start, crises))
        elif party.total() >= deadline:
            notes.append(finish(party, hero, "timeout", deadline, labels))
            notes.extend(world_events.end_patrol(hero, deadline, crises))
    return notes


def kinds(party):
    s = party.state
    channel = s.get("channel", {})
    if live := channel.get("live"):
        return ["chat", "thank", "play", *(["task"] if live.get("task") else []), "end"]
    offers = ["start"]
    if s.get("home") and daily.enabled(s, "housing") and not s["home"].get("studio"):
        offers.append("studio")
    offers.extend(k for k in SLOTS if channel.get("gear", {}).get(k, 0) < 3)
    return offers


def command(party, kind):
    s = party.state
    tag = (party.key, s["created_at"], s["name"], s["turn"], kind)
    return "broadcast " + blake2s(repr(tag).encode(), digest_size=12).hexdigest()


def select(party, token):
    for kind in kinds(party):
        if command(party, kind) == "broadcast " + token:
            return kind
    raise ValueError("expired broadcast action")


def _task(party, channel, labels):
    hero = party.state
    air = channel["live"]
    task = air.pop("task")
    rng = _rng(party, hero, air["number"], task)
    air["online"] += rng.randint(3, 12)
    air["peak"] = max(air["peak"], air["online"])
    air["mood"] = min(100, air["mood"] + 8)
    cash = price(hero, 50) * rng.randint(2, 5)
    if studio(hero):
        cash += cash // 4
    air["bonus"] = int(cash * factor(channel))
    _pay(party, hero, air["bonus"], labels[task])
    feed.add(channel, max(1, air["online"] // 8))
    return labels[task] + " · +" + str(air["bonus"])


def perform(party, kind, labels):
    s = party.state
    channel = s.setdefault(
        "channel", {"followers": 0, "sessions": 0, "earned": 0, "gear": {}}
    )
    if kind == "start":
        _start(party, channel)
        return labels["start"] + " · " + labels[channel["live"]["task"]]
    if kind == "end":
        return finish(party, s, "end", party.total(), labels)
    if kind == "studio":
        s["home"]["studio"] = True
        return labels["studio"]
    if kind in SLOTS:
        index = channel["gear"].get(kind, 0)
        cost = price(s, SLOTS[kind][index])
        if cost:
            bank.spend(party, cost, labels[kind])
        channel["gear"][kind] = index + 1
        return labels[kind] + f" · {index + 1}/3"
    return _task(party, channel, labels) if kind == "task" else labels[kind]


def react(party, kind, said, labels):
    s = party.state
    air = s.get("channel", {}).get("live")
    if not air or not enabled(party):
        return []
    gain = {"thank": 6, "chat": 4, "play": 2}.get(kind, 0)
    if not kind:
        gain = sum(points for points, pattern in SIGNS if pattern.search(said or ""))
    money = tick(party, s, air, gain)
    _pay(party, s, money, labels["tips"])
    return [labels["lag"]] * int(air["lag"]) + [
        labels[air["event"]],
        labels["now"].format(**air) + f" · +{money}",
    ]


def scene(party, labels):
    s = party.state
    channel = s.get("channel", {})
    if not channel or not enabled(party):
        return {}
    context = {k: channel[k] for k in ("sessions", "followers", "earned")}
    air = channel.get("live")
    if air:
        context.update(online=air["online"], mood=air["mood"], until=air["until"])
        if air.get("guest"):
            context["guest"] = air["guest"]
        for key in ("event", "task"):
            if air.get(key):
                context[key] = labels[air[key]]
    return context


def card(party, labels, can_act):
    s = party.state
    if not enabled(party) or not (s.get("channel") or can_act):
        return {}
    channel = s.get("channel", {})
    gear = channel.get("gear", {})
    details = [
        labels["stats"].format(
            followers=channel.get("followers", 0),
            sessions=channel.get("sessions", 0),
            earned=channel.get("earned", 0),
        )
    ]
    if studio(s):
        details.append(labels["bonus"])
    if gear:
        details.append(
            " · ".join(labels[k] + " " + str(n) + "/3" for k, n in gear.items())
        )
    live = channel.get("live", {})
    if live:
        details += [
            labels["now"].format(**live),
            labels["time"].format(minutes=max(0, live["until"] - party.total())),
        ]
        if live.get("event"):
            details.append(labels[live["event"]])
    offers = {}
    for key in kinds(party) if can_act else ():
        title = labels[key]
        info = labels["duration"] if key == "start" else title
        help_text = ""
        ready = True
        if key in SLOTS:
            index = gear.get(key, 0)
            cost = price(s, SLOTS[key][index])
            title += f" · {index + 1}/3 · " + economy.label(s, str(cost))
            help_text = labels["gear_help"][list(SLOTS).index(key)]
            info = title + " · " + help_text
            ready = bank.spendable(party, s) >= cost
        if key == "task":
            title += " · " + labels[live["task"]]
            info = title
        offers[key] = {
            "label": title,
            "help": help_text,
            "detail": info,
            "ready": ready,
            "command": command(party, key),
        }
    return {
        "title": labels["title"],
        "summary": "\n".join(details),
        "offers": offers,
        "gear": labels["gear"],
        "log": labels["log"],
        "slots": list(SLOTS),
        "confirm": labels["confirm"],
        "history": [
            labels[row["reason"]] + " · " + labels["summary"].format(**row)
            for row in reversed(channel.get("history", ()))
        ],
    }


SPOKEN = {
    "start": {
        "начинаю стрим",
        "начать стрим",
        "начинаю эфир",
        "начать эфир",
        "выхожу в эфир",
        "go live",
        "start stream",
        "start streaming",
        "配信を始める",
        "配信を開始",
        "开始直播",
    },
    "end": {
        "завершаю эфир",
        "завершаю стрим",
        "завершить эфир",
        "выключаю стрим",
        "end broadcast",
        "end stream",
        "stop streaming",
        "配信を終了",
        "配信を終える",
        "结束直播",
    },
    "chat": {
        "отвечаю зрителям",
        "отвечаю чату",
        "answer viewers",
        "reply to chat",
        "視聴者に答える",
        "回答观众",
    },
    "thank": {
        "благодарю за донаты",
        "thank supporters",
        "投げ銭にお礼を言う",
        "感谢打赏",
    },
    "play": {"играю раунд", "play a round", "ゲームをプレイ", "玩一局游戏"},
    "day": {
        "рассказываю о своём дне",
        "рассказываю о своем дне",
        "talk about my day",
        "今日の出来事を話す",
        "聊聊今天的经历",
    },
    "outfit": {"показываю наряд", "show my outfit", "服装を見せる", "展示穿搭"},
    "dance": {"танцую", "dance", "踊る", "跳舞"},
}


def spoken(party, message):
    if not enabled(party):
        return None
    text = " ".join(message.casefold().split()).rstrip(".!。！")
    live = party.state.get("channel", {}).get("live", {})
    for key in kinds(party):
        if text in SPOKEN.get(live.get("task") if key == "task" else key, ()):
            return command(party, key)
    return None
