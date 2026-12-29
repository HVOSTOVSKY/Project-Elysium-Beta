"""Shared factions with individual ranks and daily assignments."""

import hashlib
import json
import zlib

from . import factions, quests

ATTITUDES = (10, 15, -20, 5, 10, 0)
VERBS = {
    "spawn": ("create faction", "создать фракцию", "派閥を作成", "创建派系"),
    "join": ("join faction", "вступить во фракцию", "派閥に加入", "加入派系"),
    "task": ("faction task", "задание фракции", "派閥の依頼", "派系任务"),
    "merit": ("award merit", "заслуга перед фракцией", "派閥の功績", "派系功绩"),
}


def assignment(key, hero, name, day, word):
    seed = f"{key}:{hero}:{name}:{day}".encode()
    tag = hashlib.blake2s(seed, digest_size=6).hexdigest()
    return f"{name[:52]} · {word} {day} ({tag})".replace("|", "/"), zlib.crc32(seed)


def card(party, labels):
    s = party.state
    groups = factions.items(party)
    names = {name.casefold() for name in groups}
    used = {g.get("preset") for g in groups.values()}
    titles = {row["название"] for row in quests.items(party)}
    presets, rows = [], []

    def offer(kind, name, detail):
        data = json.dumps(
            [s["seed"], s["created_at"], s["turn"], s["name"], kind, name, detail]
        )
        key = hashlib.blake2s(data.encode(), digest_size=12).hexdigest()
        return {
            "name": name,
            "label": labels[kind],
            "detail": detail,
            "command": "faction @" + key,
        }

    for i, (name, goal, *_) in enumerate(labels["presets"]):
        if len(groups) < 40 and i not in used and name.casefold() not in names:
            presets.append(offer("spawn", name, goal))

    for name, g in groups.items():
        lines = [
            g.get("описание"),
            g.get("цель"),
            labels["balance"].format(g["отношение"], g["влияние"]),
        ]
        for field, key in (("союзы", "allies"), ("конфликты", "enemies")):
            if g.get(field):
                lines.append(labels[key] + " · " + ", ".join(g[field]))
        for event in party.world().get("события_фракций", []):
            if event["фракция"] == name and event["статус"] == "ожидает":
                day, minutes = divmod(event["срок"], 1440)
                lines.append(
                    labels["event"].format(
                        day + 1, minutes // 60, minutes % 60, event["название"]
                    )
                )
        row = s.get("memberships", {}).get(name)
        offers = {}
        if row is None:
            offers["join"] = offer(
                "join", name, labels["entry"].format(min(100, g["отношение"] + 10))
            )
        else:
            rank, merits = row["rank"], row["merits"]
            lines.append(labels["progress"].format(labels["ranks"][rank], merits))
            next_rank = min(3, rank + int((merits + 1) % 3 == 0))
            offers["merit"] = offer(
                "merit",
                name,
                labels["progress"].format(labels["ranks"][next_rank], merits + 1),
            )
            title, index = assignment(
                s["seed"], s["name"], name, party.day, labels["word"]
            )
            if row.get("day") == party.day or title in titles:
                lines.append(labels["taken"])
            else:
                if "preset" in g:
                    jobs = labels["presets"][g["preset"]][2:]
                    task = jobs[index % len(jobs)]
                else:
                    task = labels["custom"] + " " + (g.get("цель") or name)
                offers["task"] = offer("task", name, task.strip()[:180])
        rows.append(
            {"name": name, "detail": "\n".join(filter(None, lines)), "offers": offers}
        )
    return {k: labels[k] for k in ("title", "confirm", "spawn")} | {
        "presets": presets,
        "groups": rows,
    }


def choices(book):
    for item in book["presets"]:
        yield "spawn", item
    for row in book["groups"]:
        yield from row["offers"].items()


def spoken(party, message, labels, *, manage=True):
    verb, sep, target = message.replace("：", ":").partition(":")
    if not sep:
        return None
    verb = verb.strip().casefold()
    if verb == "фракция":
        action, _, target = target.strip().partition(" ")
        verb = {
            "создать": "create faction",
            "вступить": "join faction",
            "заслуга": "award merit",
            "квест": "faction task",
            "задание": "faction task",
        }.get(action.casefold(), "")
    if not manage and (verb in VERBS["spawn"] or verb in VERBS["merit"]):
        return "faction @denied"
    if not any(verb in words for words in VERBS.values()):
        return None
    matches = [
        item["command"]
        for op, item in choices(card(party, labels))
        if verb in VERBS[op] and item["name"].casefold() == target.strip().casefold()
    ]
    if len(matches) == 1:
        return matches[0]
    return None


def perform(party, token, labels):
    selected = next(
        (
            (op, item)
            for op, item in choices(card(party, labels))
            if item["command"] == "faction " + token
        ),
        None,
    )
    if not selected:
        raise ValueError
    op, item = selected
    name = item["name"]
    s = party.state
    if op == "spawn":
        i = next(i for i, p in enumerate(labels["presets"]) if p[0] == name)
        if not factions.record(party, f"{name} | | {item['detail']}"):
            raise ValueError
        party.world()[factions.KEY][name].update(
            preset=i, влияние=20, отношение=ATTITUDES[i]
        )
    elif op == "join":
        if not factions.record(party, f"отношение|{name}|+10"):
            raise ValueError
        s.setdefault("memberships", {})[name] = {"rank": 0, "merits": 0}
    else:
        row = s["memberships"][name]
        if op == "merit":
            row["merits"] += 1
            if row["merits"] % 3 == 0:
                row["rank"] = min(3, row["rank"] + 1)
        else:
            title, _ = assignment(s["seed"], s["name"], name, party.day, labels["word"])
            task = item["detail"].replace("|", "/").replace(";", ",")
            if not quests.record(party, f"{title} | {task} | {task}"):
                raise ValueError
            party.world()[quests.KEY][-1]["этапы"][0]["поручено"] = s["name"]
            row["day"] = party.day
    return " · ".join([s["name"], name, item["label"], item["detail"]])
