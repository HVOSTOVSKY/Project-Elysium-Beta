"""Import opt-in in-game counters and gear without text, payments or active sessions."""

from plugins.gm import publicity
from plugins.gm.table import require

SLOTS = {
    "камера": "camera",
    "микрофон": "mic",
    "свет": "light",
    "компьютер": "pc",
    "интернет": "link",
    "студия": "set",
    "оформление": "overlay",
    "модерация": "mods",
}


def _row(world, key, name):
    rows = world.get(key, {})
    require(isinstance(rows, dict))
    row = rows.get(name, {})
    require(isinstance(row, dict))
    return row


def _count(row, key, maximum=10**9):
    value = row.get(key, 0)
    if (
        isinstance(value, str)
        and value.isascii()
        and value.isdecimal()
        and len(value) <= 10
    ):
        value = int(value)
    require(type(value) is int and 0 <= value <= maximum)
    return value


def restore(state, world):
    skipped = skipped_rivals = 0
    for hero in (state, *state["heroes"].values()):
        name = hero["name"]
        live = _row(world, "стримы", name)
        account = _row(world, "соцсети", name)
        slots = _row(world, "снаряга", name)
        gear = {
            slot: level
            for key, slot in SLOTS.items()
            if (level := _count(slots, key, 3))
        }
        skipped += bool(live.get("эфир"))
        channel = {
            "gear": gear,
            "followers": max(_count(live, "подписчики"), _count(account, "подписчики")),
            "sessions": _count(live, "сессий"),
            "earned": _count(live, "заработано"),
        }
        club = _row(world, "фанаты", name)
        for source, target in (
            ("фан-клуб", "fans"),
            ("встречи", "meetings"),
            ("встреча_день", "meet_day"),
            ("подарки", "gifts"),
        ):
            if n := _count(club, source):
                channel[target] = n
        today = state["hour"] // 24 + 1
        require(channel.get("meet_day", 0) <= today)
        if events := _count(account, "скандал", 3):
            channel["scandals"] = events
            channel["scandal_day"] = _count(account, "спад_скандала", today) or today
        row = _row(world, "соперницы", name)
        if row:
            who = row.get("имя")
            require(isinstance(who, str))
            if who not in state["npcs"] or state["npcs"][who].get("dead"):
                skipped_rivals += 1
            else:
                rival = {
                    "name": who,
                    "followers": _count(row, "подписчики"),
                    "war": _count(row, "война", 3),
                    "since": _count(
                        row, "с", state["hour"] * 60 + state.get("minute", 0)
                    ),
                }
                if "дельта" in row:
                    gap = row["дельта"]
                    require(type(gap) is int and abs(gap) <= 10**9)
                    rival["gap"] = gap
                if hit := _count(row, "выпад_день", today):
                    rival["hit_day"] = hit
                channel["rival"] = rival
        if any(channel.values()):
            era = state.get("era") or "современность"
            require(era in {"современность", "будущее"})
            state["era"] = era
            publicity.seed(state, channel)
            hero["channel"] = channel
    return skipped, skipped_rivals
