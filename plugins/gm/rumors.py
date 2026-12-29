"""Propagate reports through contacts and places while retaining witness distance."""

import random
import re
import zlib

from . import kinship, knowledge, npc_mood

SPREAD = 2
FRESH_DAYS = 10
KEEP = 20
_MUTE = re.compile(
    r"безмолвн|немой|немая|скелет|нежит|зомби|голем|мертвец|поднят\w* (?:мертв|некромант)|"
    r"\b(?:mute|skeleton|undead|zombie|golem)\b|ゾンビ|ゴーレム|骷髅|僵尸|不死者|無口な石像", re.I)
_REACT = {"пьянка", "драка", "кровь", "колдовство", "кража"}


def speaker(npc):
    personality = npc.get("details", {}).get("характер", "")
    return not npc.get("dead") and not _MUTE.search(f'{npc.get("role", "")} {npc.get("notes", "")} {personality}')


def active(row):
    return not (row.get("denied") or row.get("hushed") or row.get("stale") or row.get("circle"))


def about(row):
    return row.get("about", [row["subject"]])


def named(claim, who):
    name = knowledge.roster_key(who)
    if not name:
        return False
    boundary = r"[^\W\u3040-\u30ff\u3400-\u9fff]"
    kana = r"[\u30a0-\u30ff]"
    left = kana if re.fullmatch(kana, name[0]) else boundary
    right = kana if re.fullmatch(kana, name[-1]) else boundary
    return bool(re.search(rf"(?<!{left}){re.escape(name)}(?!{right})", knowledge.roster_key(claim)))


def mentions(row, who):
    if who in about(row):
        return True
    return named(row["text"], who)


def heard(row, who):
    return active(row) and who in row["heard"] and not mentions(row, who)


def record(party, subject, claim, *, kind="", public=True, partner=""):
    s = party.state
    if (not claim.strip() or len(claim) > 160
            or subject not in {s["name"], *s["npcs"], *s.get("heroes", {})}):
        raise ValueError("invalid report")
    participants = [subject, partner] if partner else [subject]
    witnesses = {n.name for n in party.near_npcs() if n.name not in participants and speaker(s["npcs"][n.name])}
    if not public and not witnesses:
        raise ValueError("no local witnesses")
    rows = s.setdefault("rumors", [])
    row = next((r for r in rows if r["text"] == claim and r["subject"] == subject
                and about(r) == participants and active(r) and r.get("public", True) == public), None)
    if row is None:
        s["rumor_id"] = 1 + max([s.get("rumor_id", 0), *(r["id"] for r in rows)])
        row = {"id": s["rumor_id"], "subject": subject, "about": participants, "text": claim,
               "heard": [], "public": public, "denied": False, "kind": kind, "reactions": {}}
        rows.append(row)
        del rows[:-KEEP]
    received = row.setdefault("received", dict.fromkeys(row["heard"], row.get("day", party.day)))
    for name in sorted(witnesses):
        received.setdefault(name, party.day)
    row["day"] = party.day
    row.setdefault("hands", dict.fromkeys(row["heard"], 0)).update(dict.fromkeys(witnesses, 0))
    row["heard"] = sorted(set(row["heard"]) | witnesses)
    return f"#{row['id']} · {subject} · {claim}"


def deny(party, key):
    row = next((r for r in party.state.get("rumors", []) if str(r["id"]) == key), None)
    if not row or not active(row):
        raise ValueError("missing rumour")
    row["denied"] = True
    row["reactions"] = {}
    return f"#{key}"


def pass_on(party, row, day, places, graph, labels):
    if not active(row):
        return
    if day - row["day"] > FRESH_DAYS:
        row.update(stale=True, reactions={})
        return
    if day <= row["day"]:
        return
    prior = set(row["heard"])
    if row.get("seeded") and not prior:
        row.update(hushed=True, public=False, reactions={})
        return
    if not prior and not row.get("public", False):
        return
    others = [name for name in places if name not in prior and not mentions(row, name)]
    close = [n for n in others if graph.get(n, set()) & prior]
    sites = {places[n] for n in prior if n in places and places[n]}
    near = [n for n in others if places[n] in sites]
    pool = close or near or (others if row.get("public", True) else [])
    if not pool:
        return
    rng = random.Random(zlib.crc32(f"{party.key}:{row['text']}:{day}".encode()))
    told = rng.sample(pool, min(SPREAD, len(pool)))
    hands = row.setdefault("hands", dict.fromkeys(prior, 0))
    for name in told:
        if close:
            sources = graph[name] & prior
        elif near:
            sources = {n for n in prior if places.get(n) == places[name]}
        else:
            sources = prior
        row.setdefault("received", {})[name] = day
        hands[name] = 1 + min((hands.get(n, 1) for n in sources), default=0)
        if row.get("kind") in _REACT:
            row.setdefault("reactions", {})[name] = day + 2
            remaining = (day + 1) * 1440 - party.total()
            if remaining > 0:
                npc_mood.add(party.state["npcs"][name], party.total(), labels["emotion_rumor"], remaining)
    row["heard"] = sorted(prior | set(told))


def tick(party, old, labels):
    s = party.state
    if not s.get("rumors") or party.day <= old // 1440 + 1 or "reputation" in s.get("disabled", ()):
        return
    places = {n: v["location"].casefold().strip() for n, v in s["npcs"].items() if speaker(v)}
    graph = knowledge.neighbors(party.world())
    warm = kinship.supporters(s)
    for row in s["rumors"]:
        expires = row["day"] + FRESH_DAYS - any(mentions(row, hero) for hero in warm)
        for day in range(old // 1440 + 2, min(party.day, expires) + 1):
            pass_on(party, row, day, places, graph, labels)
        if party.day > expires:
            row["stale"] = True
        row["reactions"] = {n: end for n, end in row.get("reactions", {}).items()
                            if active(row) and end > party.day}


def accounts(rows, who):
    result = []
    for row in reversed(rows):
        if heard(row, who):
            result.append({"text": row["text"], "hops": row.get("hands", {}).get(who, 1),
                           "disapproves": who in row.get("reactions", {})})
            if len(result) == 2:
                break
    return result


def describe(rows, who, labels):
    result = []
    for item in accounts(rows, who):
        how = ("witness", "first", "indirect", "distorted")[min(3, item["hops"])]
        bits = [labels[how], item["text"]]
        if item["disapproves"]:
            bits.append(labels["reaction"])
        result.append(" · ".join(bits))
    return result


def scene(party, status):
    rows = status.pop("rumors", [])
    status["heard_here"] = {
        n.name: notes for n in party.near_npcs() if (notes := accounts(rows, n.name))
    }
    status["town_talk"] = [r["text"] for r in reversed(rows) if active(r) and r.get("public", True)][:3]


def drop(s, who):
    for row in s.get("rumors", []):
        if who in row["heard"]:
            row["heard"].remove(who)
        for key in ("hands", "received", "reactions"):
            row.get(key, {}).pop(who, None)
