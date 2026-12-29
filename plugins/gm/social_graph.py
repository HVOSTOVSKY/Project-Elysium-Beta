"""Personal contact maps, journal records and editor actions for one hero."""

import re

from . import knowledge as k

KEYS = {"связь", "connection", "人間関係", "人际关系"}
SEP = re.compile(r"\s+[—–-]\s+")
DASHES = {"-", "—", "–"}
TONE = {
    "холодно": -2,
    "нейтрально": 0,
    "тепло": 2,
    "cold": -2,
    "neutral": 0,
    "warm": 2,
    "冷淡": -2,
    "中立": 0,
    "親密": 2,
    "亲密": 2,
}


def editor(state, actor, labels):
    raw = state.get("ledger", {}).get(k.TIES, {}).get(actor, {})
    visible = k.connections(state.get("ledger", {}), actor)
    edges, rivals = [], []
    for left, rows in raw.items():
        for row in rows:
            role = k.TYPES[row["кем"]]
            right, warmth = row["с кем"], row["тепло"]
            edges.append(
                {
                    "left": left,
                    "right": right,
                    "role": role,
                    "warmth": warmth,
                    "text": f"{left} → {right} · {labels['roles'][role]} ({warmth:+})",
                }
            )
        hostile = [
            r
            for r in visible[left]
            if k.TYPES[r["кем"]] in {"rival", "enemy", "partner"}
        ]
        if hostile:
            rival = min(hostile, key=lambda r: r["тепло"])
            rivals.append(left + " → " + rival["с кем"])
    return {
        **labels["contacts"],
        "roles": labels["roles"],
        "edges": edges,
        "rivals": rivals,
        "owner": actor,
    }


def change(party, actor, data):
    if "reputation" in party.state.get("disabled", ()):
        raise ValueError("contacts disabled")
    verb = data.get("value")
    if verb == "clear":
        if data.get("confirm") is not True:
            raise ValueError("confirm clearing all connections")
        k.clear(party, actor)
        return actor
    left, right = data.get("left"), data.get("right")
    people = party.state["npcs"]
    if not isinstance(left, str) or left not in people:
        raise ValueError("unknown source")
    if verb == "drop":
        if data.get("confirm") is not True or right is not None:
            raise ValueError("confirm removing all outgoing connections")
        k.clear(party, actor, left)
        return left
    if not isinstance(right, str) or right not in people or left == right:
        raise ValueError("invalid connection")
    if verb == "remove":
        if data.get("confirm") is not True:
            raise ValueError("confirm removing the selected row")
        k.clear(party, actor, left, right)
        return left + " → " + right
    if verb == "add" and isinstance(data.get("role"), str) and data["role"] in k.ROLES:
        role, default = k.ROLES[data["role"]]
        tone = data.get("warmth", default)
        if type(tone) is not int or ("warmth" in data and tone not in (-2, 0, 2)):
            raise ValueError("invalid relationship tone")
    else:
        raise ValueError("invalid relationship")
    k.link(party, left, right, role, tone, actor=actor)
    return left + " → " + right


def record(party, key, value, selected, labels):
    state = party.state
    raw = key.strip().partition(" ")[2].strip()
    heroes = (state["name"], *state.get("heroes", {}))
    owner = selected or state["name"]
    if raw:
        owner = k.roster(heroes).get(k.roster_key(raw))
    if owner not in heroes or (selected and owner != selected):
        raise ValueError("wrong hero")
    names = k.roster(state["npcs"])

    def resolve(text):
        who = names.get(k.roster_key(text.strip(" «»")))
        if not who:
            raise ValueError("unknown or ambiguous contact")
        return who

    source, tail = SEP.split(value, maxsplit=1)
    left = resolve(source)
    if tail in DASHES:
        return change(party, owner, {"value": "drop", "left": left, "confirm": True})
    target, _, word = tail.rpartition(" ")
    if word in DASHES:
        right = resolve(target)
        if left == right or "reputation" in state.get("disabled", ()):
            raise ValueError("invalid relationship")
        k.link(party, left, right, "", 0, actor=owner)
        return left + " → " + right
    tone = TONE.get(word.casefold())
    if tone is not None:
        tail = target
    roles = {**k.TYPES, **{key: key for key in k.ROLES}}
    roles.update({label.casefold(): role for role, label in labels["roles"].items()})
    for label in sorted(roles, key=len, reverse=True):
        if tail.casefold().endswith(" " + label):
            right = resolve(tail[: -len(label)])
            stored, default = k.ROLES[roles[label]]
            if left == right or "reputation" in state.get("disabled", ()):
                raise ValueError("invalid relationship")
            if label in k.TYPES:
                stored = label
            k.link(
                party,
                left,
                right,
                stored,
                default if tone is None else tone,
                actor=owner,
            )
            return left + " → " + right
    raise ValueError("unknown relationship")
