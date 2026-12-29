"""Rumour transmission, public standing and overlapping emergencies."""

from hashlib import blake2s

from . import daily, housing, illness, law, scene_reports


def consequences(party, verb, arg, labels):
    s = party.state
    if not daily.enabled(s, "reputation"):
        return
    if verb == "aid":
        s["reputation"] = min(100, s["reputation"] + 2)
        for npc in s["npcs"].values():
            if npc.get("faction") == arg:
                npc["trust"] = min(10, npc["trust"] + 1)
    if verb in ("steal", "fight"):
        scene_reports.direct(party, verb, labels)
        if not party.near_npcs():
            return
        s["reputation"] = max(-100, s["reputation"] - 3)
        for n in party.near_npcs():
            npc = s["npcs"][n.name]
            npc["trust"] = max(-10, npc["trust"] - 1)


def risks(party):
    s = party.state
    who = s["name"]
    return {
        "patrol": bool(
            s.get("channel", {}).get("live") and daily.enabled(s, "law")
            and law.attention(party, who) >= 40
        ),
        "triage": bool(
            s["wounds"] and illness.state(party, who) and daily.enabled(s, "illness")
        ),
        "insolvency": bool(
            s.get("home")
            and s.get("debt")
            and not s.get("job")
            and daily.enabled(s, "housing")
            and s["coins"] < housing.payment(s["home"])
        ),
        "wanted": bool(
            law.attention(party, who) >= 60
            and s["reputation"] < 0
            and daily.enabled(s, "law")
        ),
        "exposure": bool(
            s["hunger"] >= 4 and s.get("bleed") and daily.enabled(s, "needs")
        ),
    }


def _resolved(s, row, minute, labels):
    s["crisis_log"] = [
        *s.get("crisis_log", []),
        dict(row, result="resolved", until=minute),
    ][-30:]
    return "✓ " + labels["resolved"].format(event=labels[row["key"]])


def end_patrol(hero, minute, labels):
    for row in hero.get("crises", []):
        if row["key"] == "patrol":
            hero["crises"].remove(row)
            return [hero["name"] + " · " + _resolved(hero, row, minute, labels)]
    return []


def crises(party, labels):
    s = party.state
    latest = {c["key"]: c for c in s.get("crises", [])}
    notes = []
    for key, active in risks(party).items():
        if key in s.get("crisis_choices", {}):
            continue
        if active and key not in latest:
            latest[key] = {"key": key, "since": party.total()}
            notes.append("⚠ " + labels[key])
        elif not active and key in latest:
            notes.append(_resolved(s, latest.pop(key), party.total(), labels))
    s["crises"] = list(latest.values())
    return notes


def available(party):
    s = party.state
    if s.get("crises"):
        return True
    choices = s.get("crisis_choices")
    return bool(
        choices
        and any(active and key in choices for key, active in risks(party).items())
    )


def _token(s, key, revision):
    value = (s["created_at"], s["name"], revision, key)
    return blake2s(repr(value).encode(), digest_size=12).hexdigest()


def card(party, labels, enabled):
    s = party.state
    choices = s.get("crisis_choices", {})
    if not (s.get("crises") or s.get("crisis_log") or choices):
        return {}
    opened, closed = [], []
    active = risks(party)
    for item in s.get("crises", []):
        key = item["key"]
        row = {
            "title": labels[key],
            "prompt": labels[key + "_prompt"],
            "since": item["since"],
        }
        if enabled:
            row["command"] = "crisis " + _token(s, key, s["turn"])
        opened.append(row)
    for key, item in choices.items():
        row = {"title": labels[key], "outcome": item["outcome"], "until": item["until"]}
        if enabled and active.get(key):
            row["command"] = "crisis " + _token(s, key, s["turn"])
        closed.append(row)
    history = [
        {
            "title": labels[item["key"]],
            "outcome": item.get("outcome", labels["automatic"]),
            "until": item["until"],
        }
        for item in reversed(s.get("crisis_log", []))
        if choices.get(item["key"]) != item
    ]
    return {
        "open": opened,
        "closed": closed,
        "history": history,
        **{
            k: labels[k]
            for k in ("title", "record", "hint", "again", "confirm", "journal")
        },
    }


def scene(party, status, labels):
    book = card(party, labels, False)
    if book.get("open"):
        status["dilemmas"] = book["open"]
    if book.get("closed"):
        status["decisions"] = book["closed"]


def decide(party, arg, labels):
    s = party.state
    token, sep, outcome = arg.partition("|")
    key = next((k for k in risks(party) if token == _token(s, k, s["turn"] - 1)), None)
    if not key:
        raise ValueError("stale dilemma")
    choices = s.setdefault("crisis_choices", {})
    if key in choices:
        if sep or not risks(party)[key]:
            raise ValueError("unavailable dilemma")
        del choices[key]
        s.setdefault("crises", []).append({"key": key, "since": party.total()})
        return "⚠ " + labels[key] + " · " + labels[key + "_prompt"]
    current = next((r for r in s.get("crises", []) if r["key"] == key), None)
    outcome = outcome.strip()
    if not current or not 1 <= len(outcome) <= 120:
        raise ValueError("invalid outcome")
    s["crises"].remove(current)
    entry = dict(
        current, turn=s["turn"], result="chosen", outcome=outcome, until=party.total()
    )
    choices[key] = entry
    s["crisis_log"] = [*s.get("crisis_log", []), entry][-30:]
    return "✓ " + labels[key] + " · " + outcome
