"""Track who learned a fact and how it travelled through the cast."""

import random
import re
import zlib

ACTIONS = ("npc_learn", "npc_forget", "npc_link", "npc_unlink")
FACTS = "знает"
TIES = "связи"
NOTIFIED = "связи_напомнил"
FRESH = "знает_свежее"
ROLES = {
    "friend": ("друг", 2), "acquaintance": ("знакомый", 1), "colleague": ("коллега", 0),
    "neighbor": ("сосед", 0), "boss": ("босс", 1), "rival": ("соперник", -2),
    "enemy": ("враг", -3), "ex": ("бывший", -1), "family": ("родня", 1),
    "partner": ("любовник", 2),
}
TYPES = {value: key for key, (value, _) in ROLES.items()} | {
    "подруга": "friend", "знакомая": "acquaintance", "соседка": "neighbor",
    "соперница": "rival", "бывшая": "ex", "любовница": "partner",
}
_FAMILY = re.compile(
    r"мам|пап|мать|отец|отчим|мачех|брат|сестр|дочь|сын|родств|семья|муж|жена|парень|бойфренд|"
    r"\b(?:sister|brother|father|mother|family|partner|son|daughter|wife|husband)\b|家族|家人|父|母|兄|姉|姐|妹|弟", re.I)
_ROUTINE = re.compile(
    r"курс|работа|учёб|финанс|деньг|свидан|поцелу|роман|фото|блог|подписчик|"
    r"\b(?:job|work|money|photos?|blog|studies|course)\b|仕事|工作|写真|照片|勉強|学习|財務|财务", re.I)
_SERIOUS = re.compile(r"преступл|воро?вств|краж|долг\w*\s+коллектор|crime|theft|stolen|犯罪|窃盗|盗窃", re.I)


def roster_key(name):
    return " ".join(name.casefold().replace("ё", "е").split())


def contact_name(people, name):
    """Only full names and recorded aliases identify a contact on writes."""
    if name in people:
        return name
    key = roster_key(name)
    matches = [who for who in people if roster_key(who) == key]
    if not matches:
        matches = [
            who for who, row in people.items()
            if any(roster_key(old) == key for old in row.get("former_names", ()))
        ]
    if len(matches) > 1:
        raise ValueError("ambiguous contact")
    return matches[0] if matches else name


def roster(names):
    full, first = {}, {}
    for who in names:
        key = roster_key(who)
        head = key.split()[0]
        first[head] = who if head not in first else None
        full[key] = who if key not in full else None
    previous = {}
    if isinstance(names, dict):
        for who, row in names.items():
            if not isinstance(row, dict):
                continue
            for alias in row.get("former_names", []):
                key = roster_key(alias)
                head = key.partition(" ")[0]
                for part in (key, head) if len(head) >= 4 else (key,):
                    if previous.setdefault(part, who) != who:
                        previous[part] = None
    return previous | first | full


def cast(world):
    result = set(world.get(FACTS, {}))
    for graph in world.get(TIES, {}).values():
        result.update(graph)
        result.update(r["с кем"] for rows in graph.values() for r in rows)
    return result


def drop(world, who):
    world.get(FACTS, {}).pop(who, None)
    if FRESH in world:
        world[FRESH] = [r for r in world[FRESH] if r["кто"] != who]
    groups = world.get(TIES, {})
    for actor, graph in list(groups.items()):
        graph.pop(who, None)
        for name, edges in list(graph.items()):
            graph[name] = [edge for edge in edges if edge["с кем"] != who]
            if not graph[name]:
                del graph[name]
        if not graph:
            del groups[actor]


def connections(world, actor):
    result = {}
    for left, rows in world.get(TIES, {}).get(actor, {}).items():
        for row in rows:
            right = row["с кем"]
            result.setdefault(left, {})[right] = row
            if row["кем"] != "босс":
                result.setdefault(right, {}).setdefault(left, dict(row, **{"с кем": left}))
    return {who: list(rows.values()) for who, rows in result.items()}


def snapshot(s):
    if "reputation" in s.get("disabled", ()):
        return {"knowledge": {}, "ties": {}}
    world = s.get("ledger", {})
    return {"knowledge": world.get(FACTS, {}), "ties": connections(world, s["name"])}


def witnesses(party, status):
    facts, ties = status.pop("knowledge"), status.pop("ties")
    return {
        n.name: {"learned": facts.get(n.name, [])[-6:], "ties": ties.get(n.name, [])[:6]}
        for n in party.near_npcs() if n.name in facts or n.name in ties
    }


def label(fact, lines):
    if fact.startswith("по слухам — "):
        return lines["rumor"] + " · " + fact.removeprefix("по слухам — ")
    return fact


def describe(who, status, lines):
    result = []
    for row in status.get("knowledge", {}).get(who, []):
        source = row["источник"]
        if source.startswith("слухи от "):
            source = lines["via"].format(who=source.removeprefix("слухи от "))
        result.append(lines["learned"].format(fact=label(row["факт"], lines), source=source,
                                             day=row["день"], confidence=row["уверенность"]))
    for row in status.get("ties", {}).get(who, []):
        role = lines["roles"][TYPES[row["кем"]]]
        result.append(f'{role} · {row["с кем"]} ({row["тепло"]:+})')
    return result


def stem(text):
    return re.sub(r"[^\w ]", "", text.casefold()).strip()[:40]


def learn(party, who, fact, source, confidence):
    world = party.world()
    rows = world.setdefault(FACTS, {}).setdefault(who, [])
    fact = " ".join(fact.split())[:120]
    key = stem(fact)
    if not key or any(stem(r["факт"]) == key for r in rows):
        return False
    rows.append({"факт": fact, "источник": source[:40], "уверенность": confidence, "день": party.day})
    del rows[:-8]
    world.setdefault(FRESH, []).append({"кто": who, "факт": fact})
    del world[FRESH][:-24]
    return True


def clear(party, actor, left=None, right=None):
    world = party.world()
    groups = world.get(TIES, {})
    graph = groups.get(actor)
    if not graph or (left is not None and left not in graph):
        raise ValueError("no matching connections")
    if right is not None:
        remaining = [edge for edge in graph[left] if edge["с кем"] != right]
        if len(remaining) == len(graph[left]):
            raise ValueError("no matching row")
        if remaining:
            graph[left] = remaining
            return
    if left is not None:
        del graph[left]
    if left is None or not graph:
        del groups[actor]
    if not groups:
        del world[TIES]


def link(party, left, right, role, warmth, *, actor=None):
    world = party.world()
    actor = actor or party.state["name"]
    group = world.setdefault(TIES, {})
    graph = group.setdefault(actor, {})
    changed = False
    for a, b in [(left, right), (right, left)]:
        edges = graph.get(a, [])
        kept = [r for r in edges if r["с кем"] != b or (a == right and "босс" in (r["кем"], role))]
        if len(kept) < len(edges):
            changed = True
            if kept:
                graph[a] = kept
            else:
                del graph[a]
    if role:
        graph.setdefault(left, []).append({"с кем": right, "кем": role, "тепло": warmth, "день": party.day})
    elif not changed:
        raise ValueError("unknown relationship")
    if not graph:
        del group[actor]
        if not group:
            del world[TIES]


def forget(party, who, which):
    world = party.world()
    records = world.get(FACTS, {})
    rows = records.get(who, [])
    if which == "all" and rows:
        rows.clear()
    elif which in {str(i + 1) for i in range(len(rows))}:
        rows.pop(int(which) - 1)
    else:
        raise ValueError("unknown fact")
    if not rows:
        del records[who]
    if not records:
        del world[FACTS]
    if FRESH in world:
        remaining = {r["факт"] for r in rows}
        pending = [r for r in world[FRESH] if r["кто"] != who or r["факт"] in remaining]
        if pending:
            world[FRESH] = pending
        else:
            del world[FRESH]


RECORDS = {"знает", "knows", "知識", "知情"}
_DASH = {"-", "—", "–"}


def witness(raw, value, *, manage, journal=False):
    who = raw.strip(" «»")
    if not who or "|" in who:
        raise ValueError("missing witness")
    text = " ".join(value.split())
    if text in _DASH or (journal and text.casefold() in {"нет", "не знает"}):
        if not manage:
            raise ValueError("cannot clear witness records")
        return "npc_forget", f"{who}|all"
    fact, bar, detail = text.partition("|")
    level = "3"
    if bar:
        match = re.fullmatch(r"(?:уверенность|confidence|確度|可信度)\s*([123])", detail.strip(), re.I)
        if not match:
            raise ValueError("invalid confidence")
        level = match[1]
    fact = re.sub(r"^(?:про|about)\s+", "", fact.strip(), flags=re.I)
    if not fact or fact in _DASH:
        raise ValueError("missing fact")
    return "npc_learn", f"{who}||{level}|{fact}"


def record(party, raw, value, lines):
    if "reputation" in party.state.get("disabled", ()):
        raise ValueError("witness records disabled")
    verb, arg = witness(raw, value, manage=True, journal=True)
    return perform(party, verb, arg, lines)


def perform(party, verb, arg, lines):
    parts = [p.strip() for p in arg.split("|")]
    names = roster(party.state["npcs"])
    who = names.get(roster_key(parts.pop(0)))
    if not who:
        raise ValueError("missing or ambiguous character")
    if verb == "npc_learn":
        source, confidence, task = parts
        if (confidence not in ("1", "2", "3") or not task or len(task) > 120 or len(source) > 40
                or not learn(party, who, task, source or lines["record"], int(confidence))):
            raise ValueError("invalid or duplicate fact")
        return who + " · " + task
    if verb == "npc_forget":
        index, = parts
        forget(party, who, index)
        return who
    if verb == "npc_unlink" and not parts:
        clear(party, party.state["name"], who)
        return who
    other = names.get(roster_key(parts.pop(0))) if parts else None
    if not other or other == who:
        raise ValueError("invalid relationship")
    if verb == "npc_unlink" and not parts:
        link(party, who, other, "", 0)
    elif verb == "npc_link" and len(parts) in (1, 2) and parts[0] in ROLES:
        role, warmth = ROLES[parts[0]]
        if len(parts) == 2:
            if parts[1] not in ("-2", "0", "2"):
                raise ValueError("invalid tone")
            warmth = int(parts[1])
        link(party, who, other, role, warmth)
    else:
        raise ValueError("invalid relationship")
    return who + " · " + other


def neighbors(world):
    result = {}
    for graph in world.get(TIES, {}).values():
        for left, rows in graph.items():
            for row in rows:
                right = row["с кем"]
                result.setdefault(left, set()).add(right)
                result.setdefault(right, set()).add(left)
    return result


def spread(party):
    world = party.world()
    people = party.state["npcs"]
    adjacent = neighbors(world)
    rng = random.Random(f"knows:{party.key}:{party.day - 1}")
    moved = 0
    for who in people:
        targets = sorted(n for n in adjacent.get(who, ()) if n in people and not people[n].get("dead"))
        if not targets or people[who].get("dead"):
            continue
        candidates = [r for r in world.get(FACTS, {}).get(who, []) if r["уверенность"] >= 2 and (
            not _ROUTINE.search(r["факт"]) or _SERIOUS.search(r["факт"]))]
        if not candidates:
            continue
        row = rng.choice(candidates)
        other = rng.choice(targets)
        fact = row["факт"].removeprefix("по слухам — ")
        if any(stem(r["факт"].removeprefix("по слухам — ")) == stem(fact)
               for r in world[FACTS].get(other, [])):
            continue
        moved += learn(party, other, "по слухам — " + fact, "слухи от " + who, row["уверенность"] - 1)
    return moved


def tick(party, old, lines):
    state, world = party.state, party.world()
    if "reputation" in state.get("disabled", ()):
        return []
    notes = []
    if party.total() // 1440 > old // 1440 and world.get(TIES):
        moved = spread(party)
        if moved >= 2:
            notes.append(lines["spread"].format(count=moved))
        actor = state["name"]
        cold = [(a, r) for a, rows in world[TIES].get(actor, {}).items() for r in rows if r["тепло"] < 0]
        if cold and party.day - world.get(NOTIFIED, {}).get(actor, 0) >= 2:
            idx = zlib.crc32(f"{party.key}:{actor}:{party.day}".encode()) % len(cold)
            who, row = cold[idx]
            notes.append(lines["cold"].format(left=who, right=row["с кем"]))
            world.setdefault(NOTIFIED, {})[actor] = party.day
    for row in world.pop(FRESH, [])[-6:]:
        who = row["кто"]
        relative = state.get("kinship", {}).get(who)
        important = relative.get("mutual", True) if relative else _FAMILY.search(state["npcs"].get(who, {}).get("bond", ""))
        if important:
            notes.append(lines["news"].format(who=who, fact=label(row["факт"], lines)))
            if len(notes) >= 3:
                break
    return notes


def spoken(message, *, manage=True):
    head, colon, value = re.sub("[:：]", ":", message.strip(), count=1).partition(":")
    if not colon:
        return ""
    word, space, raw = head.partition(" ")
    match = re.fullmatch(r"(.{1,80}?)(?: knows| знает|が知っている|知道)", head, re.I)
    if match:
        raw = match[1]
    elif not space or word.casefold() not in RECORDS:
        return ""
    try:
        verb, arg = witness(raw, value, manage=manage)
    except ValueError:
        return ("error", "illegal")
    return f"{verb} {arg}"
