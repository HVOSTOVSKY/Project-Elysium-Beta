"""Score journal and scene reactions in points, retaining the original save units."""

import re

from . import knowledge, scene_runtime

CONTACT = {"знакомец", "contact", "知人", "熟人"}
_LABEL = r"(?:отношение|attitude|好感度)"
_TOTAL = re.compile(
    rf"(?:[+\-−]\s*\d+\s*)?[（(]\s*{_LABEL}\s*[:：=]?\s*([+\-−]?\d{{1,4}})\s*[）)]",
    re.I,
)
_SCORE = re.compile(
    rf"(?:(?P<label>{_LABEL})\s*[:：=]?\s*)?(?P<sign>[+\-−]?)\s*(?P<amount>\d{{1,4}})(?:\s*[（(]([^()（）]+)[）)]|[,，]\s*(.+))?",
    re.I,
)
SCHEMA = {
    "type": "array",
    "maxItems": 4,
    "items": {
        "type": "object",
        "additionalProperties": False,
        "required": ["name", "delta", "reason"],
        "properties": {
            "name": {"type": "string", "maxLength": 80},
            "delta": {"type": "integer", "minimum": -100, "maximum": 100},
            "reason": {"type": "string", "maxLength": 160},
        },
    },
}


def points(npc):
    return round(npc.get("trust", 0) * 10)


def set_points(npc, value):
    npc["trust"] = max(-100, min(100, value)) / 10


def taper(current, delta):
    if delta <= 0:
        return delta
    for start, limit in ((95, 1), (80, 2), (60, 3), (30, 5)):
        if current >= start:
            return min(delta, limit)
    return min(delta, 15)


def parse(text):
    if total := _TOTAL.fullmatch(text):
        return True, int(total[1].replace("−", "-")), ""
    m = _SCORE.fullmatch(text)
    if not m or not (m["label"] or m["sign"]):
        return None
    amount = int(m["amount"]) * (-1 if m["sign"] in ("-", "−") else 1)
    reason = (m[4] or m[5] or "").strip()
    if not m["sign"] and reason:
        raise ValueError("use a signed change")
    return not m["sign"], amount, reason


def update(npc, change):
    absolute, amount, reason = change
    current = points(npc)
    set_points(npc, amount if absolute else current + taper(current, amount))
    if reason:
        npc["notes"] = reason[:300]


def reactions(rows):
    from .table import name

    if not isinstance(rows, list) or len(rows) > 4:
        return []
    valid = []
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"name", "delta", "reason"}:
            continue
        delta = row["delta"]
        if type(delta) is not int or not 0 < abs(delta) <= 100:
            continue
        try:
            who = name(row["name"], 80)
            reason = name(row["reason"], 160)
        except ValueError:
            continue
        valid.append({"name": who, "delta": delta, "reason": reason})
    return valid


def observe(s, rows, labels, *, renamed=None):
    from . import meetings

    previous = s.pop("_attitude_echo", {})
    roster = knowledge.roster(s["npcs"])
    if renamed:
        old, new = renamed
        roster[knowledge.roster_key(old)] = new
    current = {}
    notes = []
    for row in rows:
        who = roster.get(knowledge.roster_key(row["name"]))
        if not who or who in current or not scene_runtime.present(s, who):
            continue
        npc = s["npcs"][who]
        delta, reason = row["delta"], row["reason"]
        current[who] = [delta, " ".join(reason.casefold().split())[:60]]
        if current[who] == previous.get(who):
            continue
        before = points(npc)
        update(npc, (False, delta, reason))
        after = points(npc)
        if before != after:
            visible = (
                who
                if npc.get("meeting", {}).get("hero_knows", True)
                else meetings.alias(npc) or labels["stranger"]
            )
            notes.append(f"{visible} · ❤ {before:+d} → {after:+d}")
    if current:
        s["_attitude_echo"] = current
    return notes


def contact(state, who, raw, *, new, selected):
    """Separate a role, goal and score from the fields of a contact entry."""
    from . import kinship

    npc = state["npcs"][who]
    fields = []
    score = None
    role = ""
    goal = ""
    for index, part in enumerate(re.split(r"[;；]", raw)):
        part = part.strip()
        if not part:
            continue
        if change := parse(part):
            if score is not None:
                raise ValueError("duplicate attitude")
            score = change
            role = change[2]
        elif m := re.fullmatch(
            r"(?:хочет|wants|goal|目的|目标)\s*[:：](.+)", part, re.I
        ):
            if goal or not m[1].strip():
                raise ValueError("invalid goal")
            goal = m[1].strip()[:300]
        elif index == 0 and not re.search(r"[:：=]", part) and part[0].isalpha():
            role = part
        else:
            fields.append(part)
    if score:
        update(npc, (*score[:2], ""))
    if goal:
        npc["wants"] = npc["motive"] = goal
    if role:
        try:
            degree = kinship.lookup(kinship.ROLES, role)
        except ValueError:
            degree = None
        if degree:
            hero = (
                state
                if not selected or selected == state["name"]
                else state.get("heroes", {}).get(selected)
            )
            if not hero:
                raise ValueError("unknown hero")
            kinship.link(state, hero, who, degree)
            npc["bond"] = role
        if new:
            npc["role"] = role[:120]
        elif not degree:
            npc["notes"] = role[:300]
    if not fields and not (score or role or goal):
        raise ValueError("missing contact fields")
    return "; ".join(fields)


AXES = {"отношение", "оси", "axes", "関係値", "关系值"}
MEMORY = {"память", "memory", "記憶", "记忆"}
LIMIT = 12


def adjust(npc, raw):
    from . import npc_cards

    axes = dict(npc.get("axes", {}))
    for item in re.split(r"[;；·•|,，]", raw):
        match = re.fullmatch(
            r"\s*([^\d:+−\-：]+?)\s*[:：]?\s*([+−-]?)\s*([0-9]{1,3})\s*", item
        )
        if not match:
            raise ValueError("invalid relationship axis")
        key = npc_cards.resolve(match[1])
        if key not in npc_cards.AXES:
            raise ValueError("unknown relationship axis")
        amount = int(match[3])
        if match[2]:
            amount = axes.get(key, 0) + (amount if match[2] == "+" else -amount)
        axes[key] = min(100, max(0, amount))
    npc["axes"] = axes


def remember(npc, day, text):
    text = " ".join(text.split()).strip(" .")
    events = npc.get("memories", [])
    if not text or any(text.casefold() in e["text"].casefold() for e in events[-3:]):
        raise ValueError("empty or repeated event")
    npc["memories"] = [*events, {"day": day, "text": text[:160]}][-LIMIT:]


def restore(npc, past):
    from .table import name

    if not isinstance(past, list) or len(past) > LIMIT:
        raise ValueError("invalid memories")
    for raw in past:
        text = name(raw, 160)
        match = re.fullmatch(r"день (\d{1,9}): (.+)", text)
        npc.setdefault("memories", []).append(
            {"day": int(match[1]) if match else 0, "text": match[2] if match else text}
        )
