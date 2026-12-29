"""Independent NPC goals with timed steps and explicit, optional model planning."""

import math
import re

from .timetable import DAY

UNITS = {
    factor: re.compile(pattern)
    for factor, pattern in (
        (1 / 60, r"сек(?:унд[аыу]?)?|s|seconds?|秒"),
        (1, r"мин(?:ут[аыу]?)?|m|min(?:utes?)?|分|分钟"),
        (60, r"ч(?:ас(?:а|ов)?)?|h|hours?|時間|小时"),
        (DAY, r"д(?:ень|ня|ней|ни)?|сут(?:ки|ок)|d|days?|日|天"),
        (7 * DAY, r"нед(?:ел[яюиь]?)?|w|weeks?|週|週間|周"),
        (30 * DAY, r"мес(?:яц(?:а|ев)?)?|months?|か月|个月"),
        (365 * DAY, r"год(?:а)?|лет|years?|年"),
    )
}
WORDS = {
    word: amount
    for amount, words in (
        (1, "один одна одно одни"),
        (1.5, "полтора полторы"),
        (2, "два две"),
        (3, "три"),
        (4, "четыре"),
        (5, "пять"),
        (6, "шесть"),
        (7, "семь"),
        (8, "восемь"),
        (9, "девять"),
        (10, "десять"),
        (12, "двенадцать"),
    )
    for word in words.split()
}


def minutes(raw):
    raw = re.sub(r"^(за|через|спустя|около|примерно|на)\s+", "", raw.strip().casefold())
    first, _, unit = raw.partition(" ")
    if first in WORDS:
        amount = WORDS[first]
        unit = unit.strip()
    elif raw.startswith("пол"):
        amount, unit = 0.5, raw[3:]
    elif match := re.fullmatch(r"(\d{1,6}(?:[.,]\d{1,3})?)\s*(\D+)", raw):
        amount, unit = float(match[1].replace(",", ".")), match[2]
    else:
        amount, unit = 1, raw
    for factor, pattern in UNITS.items():
        if amount > 0 and pattern.fullmatch(unit):
            return max(1, math.ceil(factor * amount))
    raise ValueError("invalid duration")


def participant(s, who):
    npc = s["npcs"].get(who)
    if (
        not npc
        or npc.get("dead")
        or "projects" in s.get("disabled", [])
        or s.get("initiative")
    ):
        raise ValueError("unavailable participant")
    return npc


def change(party, who, raw):
    npc = participant(party.state, who)
    now = party.total()
    raw = raw.strip()
    if raw in {"-", "—", "нет", "отменён", "отменен", "сорван", "cancel"}:
        if not npc.pop("project", None):
            raise ValueError("no active plan")
        return who + " · ×"
    if raw.startswith("+"):
        project = npc.get("project")
        if not project or not re.fullmatch(r"\+\s*\d{0,3}", raw):
            raise ValueError("invalid advance")
        count = int(raw[1:].strip() or 1)
        if not count or project["done"] >= len(project["steps"]):
            raise ValueError("no remaining step")
        return " · ".join(advance(project, count, now))
    parts = [x.strip() for x in raw.split("|")]
    if not 1 <= len(parts) <= 3 or not 0 < len(parts[0]) <= 160:
        raise ValueError("invalid goal")
    steps = []
    if len(parts) > 1:
        steps = [item.strip() for item in re.split(r";|；|→|->", parts[1])]
        if len(steps) > 8 or any(not 0 < len(v) <= 120 for v in steps):
            raise ValueError("invalid steps")
    pace = minutes(parts[2]) if len(parts) == 3 else DAY
    npc["project"] = {
        "goal": parts[0],
        "steps": steps,
        "done": 0,
        "pace": pace,
        "since": now,
    }
    return who + " · " + parts[0]


def advance(project, count, at):
    start = project["done"]
    steps = project["steps"]
    end = min(len(steps), start + count)
    project.update(done=end, since=at)
    return steps[start:end] + (["✓ " + project["goal"]] if end == len(steps) else [])


def tick(party, old, new):
    changes = []
    if new <= old or "projects" in party.state.get("disabled", []):
        return changes
    for who, npc in party.state["npcs"].items():
        project = npc.get("project")
        if not project or npc.get("dead"):
            continue
        while project["done"] < len(project["steps"]):
            at = project["since"] + project["pace"]
            if at > new:
                break
            events = advance(project, 1, at)
            changes.append((at, who + " · " + " · ".join(events)))
    return [message for _, message in sorted(changes)]


def draft(ctx, state, who):
    from .director import response

    npc = participant(state, who)
    goal = npc.get("wants") or npc.get("motive")
    if not goal or len(goal) > 160 or npc.get("project"):
        raise ValueError("a goal without a plan is required")
    result = response(
        ctx,
        "Plan three small actions for this character to pursue their goal independently. "
        "Use past tense for each action. Do not make decisions for the player or other characters. "
        "Use a positive interval such as 3h or 2d in pace. Do not use separators in steps.",
        {
            "world": state["world"],
            "era": state.get("era", ""),
            "name": who,
            "role": npc.get("role", ""),
            "place": npc["location"],
            "goal": goal,
        },
        {"first": 120, "second": 120, "third": 120, "pace": 32},
    )
    if (
        not result
        or any(re.search(r"[|;；→]|->", v) for v in (goal, *result.values()))
        or goal.startswith("+")
    ):
        raise ValueError("invalid plan")
    minutes(result["pace"])
    return (
        goal
        + "|"
        + ";".join(result[k] for k in ("first", "second", "third"))
        + "|"
        + result["pace"]
    )


def scene(state):
    """Summarise nearby people for bounded narrator contexts."""
    sim = state.get("simulation", {})
    schedules = sim.get("routines", {})
    people = state.get("npcs", {})

    def rank(who):
        npc = people[who]
        return (
            not npc.get("project"),
            who not in schedules,
        )

    cast = {}
    for who in sorted(people, key=rank):
        if who in sim.get("absent", {}):
            continue
        if sim.get("company") is not None and who not in sim["company"]:
            continue
        npc = people[who]
        if npc.get("dead") or npc.get("location") != state.get("location"):
            continue
        row = {k: npc[k][:80] for k in ("role", "location") if npc.get(k)}
        if npc.get("address") and npc.get("meeting", {}).get("hero_knows", True):
            row["address"] = npc["address"]
        routine = schedules.get(who, {})
        if activity := npc.get("details", {}).get("занятие") or routine.get("activity"):
            row["activity"] = activity[:120]
        project = npc.get("project")
        if project:
            row["goal"] = project["goal"]
            done = project["done"]
            if done:
                row["completed"] = project["steps"][done - 1]
            if done < len(project["steps"]):
                row["next_step"] = project["steps"][done]
        cast[who] = row
        if len(cast) == 6:
            break
    return cast
