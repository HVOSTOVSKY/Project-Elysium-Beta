"""Track a speaker's word separately from debts and reciprocal favours."""

import re

KEY = "обещания"
SCORES = "вес слова"
LIVE = "живёт"
KEPT = "сдержано"
BROKEN = "нарушено"
ACTIONS = ("pledge", "npc_pledge", "keep_word", "break_word")


def snapshot(party):
    from . import daily

    world = party.world() if daily.enabled(party.state, "favors") else {}
    rows = world.get(KEY, [])
    return {
        "pledges": rows, "word_scores": world.get(SCORES, {}),
        "open_words": [r["id"] for r in rows if may_resolve(party.state, r)],
    }


def scheduled(party):
    return sorted(
        (row for row in snapshot(party)["pledges"] if row["статус"] == LIVE and row["до"]),
        key=lambda r: r["до"],
    )


def title(row):
    return row["кто"] + (" → " + row["кому"] if row["кому"] else "") + " · " + row["что"]


def tick(party, old, new, lines):
    return [lines["word_due"] + " · " + title(row) for row in scheduled(party) if old < row["до"] <= new]


def may_resolve(state, row):
    who = row["кто"]
    return row["статус"] == LIVE and (
        who == state["name"] or (who not in state.get("heroes", {}) and row["кому"] == state["name"])
    )


def perform(party, verb, arg, lines):
    s = party.state
    world = party.world()
    rows = world.setdefault(KEY, [])
    if verb in ("pledge", "npc_pledge"):
        delay, other, task = (item.strip() for item in arg.split("|", 2))
        task = " ".join(task.split())
        if not (delay.isascii() and delay.isdigit() and len(delay) <= 6 and int(delay) <= 525600
                and 1 <= len(task) <= 100 and "|" not in task and len(other) <= 80):
            raise ValueError("invalid promise")
        who, recipient = s["name"], other
        if verb == "npc_pledge":
            if other not in {n.name for n in party.near_npcs()}:
                raise ValueError("absent speaker")
            who, recipient = other, who
        if any(r["кто"] == who and r["что"] == task and r["статус"] == LIVE for r in rows):
            raise ValueError("duplicate promise")
        next_id = 1 + max((r["id"] for r in rows), default=0)
        if len(rows) >= 20:
            closed = next((r for r in rows if r["статус"] != LIVE), None)
            if closed is None:
                raise ValueError("all promises are active")
            rows.remove(closed)
        row = {"id": next_id, "кто": who, "кому": recipient, "что": task, "статус": LIVE,
               "до": party.total() + int(delay) if int(delay) else 0}
        rows.append(row)
    else:
        row = next((r for r in rows if str(r["id"]) == arg), None)
        if not row or not may_resolve(s, row):
            raise ValueError("inactive promise or wrong hero")
        who = row["кто"]
        kept = verb == "keep_word"
        row["статус"] = KEPT if kept else BROKEN
        scores = world.setdefault(SCORES, {})
        scores[who] = min(100, max(0, scores.get(who, 50) + (10 if kept else -15)))
        if row["кому"] in s["npcs"] and "reputation" not in s.get("disabled", []):
            from . import knowledge

            fact = " · ".join((who, lines["move_" + verb], row["что"]))
            knowledge.learn(party, row["кому"], fact, lines["move_promise"], 2)
    party.set_world(world)
    return title(row) + " · " + lines["word_score"].format(score=world.get(SCORES, {}).get(who, 50))


def sheet(sim, actor, lines):
    pending = [r for r in sim.get("pledges", []) if r["статус"] == LIVE and actor in (r["кто"], r["кому"])]
    scores = sim.get("word_scores", {})
    if not pending and actor not in scores:
        return []
    result = [lines["word_score"].format(score=scores.get(actor, 50))]
    for row in pending:
        label = lines["word_due"] if 0 < row["до"] <= sim["minutes"] else lines["move_promise"]
        result.append(label + " · " + title(row))
    return result


def spoken(s, message):
    """Recognise first-person statements only. Never infer which of several promises was meant."""
    text = message.strip().rstrip(".!。！")
    if not text or text.endswith(("?", "？")):
        return None
    match = re.fullmatch(
        r"(?:(?:я )?(?:обещаю|даю слово)\s+|I (?:promise to|give my word to)\s+|我(?:承诺|保证))(.+)"
        r"|(?:私は)?(.+)と約束(?:する|します)", text, re.I
    )
    if match:
        return "pledge 0||" + (match[1] or match[2])
    for verb, pattern in (
        ("keep_word", r"(?:я )?сдержал[аи]? (?:сво[её] )?(?:слово|обещание)|I kept my word|約束を守った|我履行了承诺"),
        ("break_word", r"(?:я )?нарушил[аи]? (?:сво[её] )?(?:слово|обещание)|I broke my word|約束を破った|我违背了承诺"),
    ):
        if m := re.fullmatch("(?:" + pattern + r")(?:\s*[:：]\s*(.+))?", text, re.I):
            target = (m[1] or "").strip().casefold()
            matches = [r for r in s["ledger"].get(KEY, []) if r["кто"] == s["name"] and r["статус"] == LIVE
                       and (not target or r["что"].casefold() == target)]
            return verb + " " + (str(matches[0]["id"]) if len(matches) == 1 else "")
    return None
