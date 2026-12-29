"""Keep a structured quest journal alongside narrative progress."""
from __future__ import annotations

import copy
import re

from . import quest_language

KEY = "журнал_заданий"
ACTIVE = "активно"
LIMIT = 60
CLOSED = {"завершено", "провалено", "в архиве"}


def items(party) -> list[dict]:
    raw = party.world().get(KEY) or []
    return _QuestSnapshot([copy.deepcopy(x) for x in raw if isinstance(x, dict)])


class _QuestSnapshot(list):
    def __init__(self, rows):
        super().__init__(rows)
        self.baseline = copy.deepcopy(rows)


def _key(row: dict) -> tuple[str, str]:
    return str(row.get("название")).casefold(), str(row.get("id", ""))


def _new_id(party, data: list[dict]) -> str:
    prefix = f"q{_stamp(party)['ход']}-"
    used = {str(row.get("id")) for row in data}
    index = len(data) + 1
    while f"{prefix}{index}" in used:
        index += 1
    return f"{prefix}{index}"


def _save(party, data: list[dict]) -> bool:
    saved = False

    def body(world):
        nonlocal saved
        baseline = getattr(data, "baseline", None)
        if baseline is None:
            current = list(data)
        else:
            before = {_key(q): q for q in baseline}
            after = {_key(q): q for q in data}
            current = [q for q in world.get(KEY) or [] if isinstance(q, dict)]
            changed = {key for key, row in after.items() if before.get(key) != row}
            removed = before.keys() - after.keys()
            live = {_key(q): q for q in current}
            if len(before) != len(baseline) or len(after) != len(data) or len(live) != len(current):
                return
            if any(live.get(key) != before.get(key) for key in changed | removed):
                return
            current = [after[key] if key in changed else q
                       for q in current if (key := _key(q)) not in removed]
            current.extend(q for key, q in after.items() if key not in before)
        ids = [q["id"] for q in current if q.get("id")]
        if len(ids) != len(set(ids)):
            return
        while len(current) > LIMIT:
            index = next((i for i, row in enumerate(current)
                          if row.get("статус") in CLOSED), None)
            if index is None:
                return
            current.pop(index)
        world[KEY] = copy.deepcopy(current)
        saved = True

    gate = getattr(party, "update_world", None)
    if gate is None:
        world = party.world()
        body(world)
        if saved:
            party.set_world(world)
    else:
        world = gate(body)
    if saved and isinstance(data, _QuestSnapshot):
        data[:] = copy.deepcopy(world.get(KEY) or [])
        data.baseline = copy.deepcopy(list(data))
    return saved


def _stamp(party) -> dict:
    now = party.time_now()
    return {"день": now.day if now else None,
            "минута": now.total() if now else None,
            "ход": int(party.world().get("ходов") or 0)}


def _matches(data: list[dict], name: str, *, exact=False) -> list[dict]:
    target = name.strip().casefold()
    if not target:
        return []
    matches = []
    for item in reversed(data):
        title = str(item.get("название") or "").casefold()
        if title == target:
            return [item]
        if not exact and title.startswith(target):
            matches.append(item)
    return matches


def record(party, raw: str) -> bool:
    """Parse quest definitions and stage updates."""
    text = (raw or "").strip()
    if not text:
        return False
    data = items(party)
    if text.lower().startswith("поручить "):
        title, _sep, who = text.split(None, 1)[1].partition("|")
        matches = _matches(data, title)
        if len(matches) != 1 or matches[0].get("статус") != ACTIVE:
            return False
        assigned = matches[0]
        cur = next((x for x in assigned.get("этапы") or []
                    if x.get("статус") == "текущий"), None)
        if cur is None or not who.strip():
            return False
        cur["поручено"] = who.strip()[:60]
        assigned["обновлено"] = _stamp(party)
        _event(assigned, "этап поручен", f"{who.strip()}: {cur.get('текст', '')}")
        return _save(party, data)
    op = text[:1]
    if op in "+!-" or text.lower().startswith("этап ") or text.lower().startswith("шаг "):
        rest = text[1:].strip() if op in "+!-" else text.split(None, 1)[1].strip()
        action = {"+": "complete", "!": "fail", "-": "archive"}.get(op)
        if text.lower().startswith("этап "):
            action, rest = "stage", rest
        elif text.lower().startswith("шаг "):
            action, rest = "step", rest
        title, sep, tail = rest.partition("|")
        matches = _matches(data, title)
        if len(matches) > 1:
            return False
        quest = matches[0] if matches else None
        if action == "stage":
            stage_name = tail.strip()
            if not quest or quest.get("статус") != ACTIVE or not sep or not stage_name:
                return False
            stages = quest.setdefault("этапы", [])
            waiting = any(s.get("статус") == "текущий" for s in stages)
            stages.append({"текст": stage_name[:180], "статус": "ожидает" if waiting else "текущий"})
            quest["обновлено"] = _stamp(party)
            _event(quest, "добавлен этап", stage_name)
            return _save(party, data)
        if action == "step":
            if quest is None and len(title.strip()) >= 3:
                who, _, extra = tail.partition("|")
                extra = re.sub(r"этап\s*\d+", "", extra, flags=re.I).strip(" ,.")
                stage_text = (extra or "первый шаг").strip()[:180]
                quest = {"id": _new_id(party, data), "название": title.strip()[:120],
                         "описание": "заведено записью «шаг» — описание "
                                     "допишет ведущая",
                         "статус": ACTIVE,
                         "этапы": [{"текст": stage_text, "статус": "готово",
                                    "закрыто": _stamp(party)}],
                         "создано": _stamp(party), "обновлено": _stamp(party),
                         "история": []}
                if who.strip() and not re.match(r"этап\b", who.strip(), re.I):
                    quest["этапы"][0]["поручено"] = who.strip()[:60]
                data.append(quest)
                _event(quest, "задание заведено шагом", stage_text)
                return _save(party, data)
            if not quest or quest.get("статус") != ACTIVE:
                return False
            stages = quest.setdefault("этапы", [])
            stage = next((s for s in stages if s.get("статус") == "текущий"), None)
            if stage is None:
                stage = next((s for s in stages if s.get("статус") == "ожидает"), None)
            if stage:
                stage["статус"] = "готово"
                stage["закрыто"] = _stamp(party)
            else:
                who, _, extra = tail.partition("|")
                extra = re.sub(r"этап\s*\d+", "", extra,
                               flags=re.I).strip(" ,.")
                named = (extra or "").strip()
                if named and (not who.strip() or named.lower() != who.strip().lower()):
                    stage = {"текст": named[:180], "статус": "готово",
                             "закрыто": _stamp(party)}
                    if who.strip():
                        stage["поручено"] = who.strip()[:60]
                    stages.append(stage)
            nxt = next((s for s in stages if s.get("статус") == "ожидает"), None)
            if nxt:
                nxt["статус"] = "текущий"
            quest["обновлено"] = _stamp(party)
            _event(quest, "этап пройден", stage.get("текст", "") if stage else "")
            return _save(party, data)
        if not quest:
            if action == "complete" and len(rest.partition("|")[0].strip()) >= 3:
                return record(party, rest)
            return False
        if action != "archive" and quest.get("статус") != ACTIVE:
            return False
        if action == "archive":
            quest["статус"] = "в архиве"
        else:
            quest["статус"] = "завершено" if action == "complete" else "провалено"
            quest["итог"] = "выполнено" if action == "complete" else "провалено"
            done = "готово" if action == "complete" else "провалено"
            for stage in quest.get("этапы") or []:
                if stage.get("статус") in ("текущий", "ожидает"):
                    stage["статус"] = done
        quest["обновлено"] = _stamp(party)
        _event(quest, quest["статус"], "")
        if not _save(party, data):
            return False
        from .chronicle import add
        add(party, f"Задание «{quest.get('название')}»: {quest['статус']}", kind="quest")
        return True

    bits = [x.strip() for x in text.split("|")]
    title = bits[0].strip(" «»\t")
    if len(title) < 3:
        return False
    matches = _matches(data, title[:100], exact=True)
    existing = matches[0] if matches else None
    if existing and existing.get("статус") == ACTIVE:
        if len(bits) > 1 and bits[1]:
            existing["описание"] = bits[1][:400]
            existing["обновлено"] = _stamp(party)
            return _save(party, data)
        return False
    stages_text = [s.strip() for s in re.split(r"\s*;\s*", bits[2])] if len(bits) > 2 else []
    stages = [{"текст": s[:180], "статус": "ожидает"} for s in stages_text if s]
    if stages:
        stages[0]["статус"] = "текущий"
    quest = {"id": _new_id(party, data),
             "название": title[:100], "описание": bits[1][:400] if len(bits) > 1 else "",
             "статус": ACTIVE, "этапы": stages, "создано": _stamp(party),
             "обновлено": _stamp(party), "история": []}
    data.append(quest)
    if not _save(party, data):
        return False
    from .chronicle import add
    add(party, f"Начато задание «{quest['название']}»", kind="quest")
    return True


def _event(quest: dict, action: str, detail: str) -> None:
    history = list(quest.get("история") or [])
    history.append({"действие": action, "подробность": detail[:180]})
    quest["история"] = history[-20:]


def heal_closed(party) -> None:
    """Close outstanding stages for quests that have already ended."""
    raw = items(party)
    changed = False
    for quest in raw:
        if quest.get("статус") not in ("завершено", "провалено"):
            continue
        done = "готово" if quest.get("статус") == "завершено" else "провалено"
        for stage in quest.get("этапы") or []:
            if isinstance(stage, dict) and stage.get("статус") in (
                    "текущий", "ожидает"):
                stage["статус"] = done
                changed = True
    if not changed:
        return
    _save(party, raw)


def scene_brief(rows: list[dict], limit: int = 6, *, actor="") -> list[dict]:
    """Keep the most recently updated active tasks in a shortened scene."""
    active = [q for q in reversed(rows) if q.get("статус") == ACTIVE]

    def turn(q):
        stamp = q.get("обновлено") or q.get("создано")
        value = stamp.get("ход") if isinstance(stamp, dict) else None
        return (not (isinstance(stamp, dict) and stamp.get("imported")), value if isinstance(value, int) else 0)

    result = []
    for q in sorted(active, key=turn, reverse=True):
        step = next((s for s in q.get("этапы") or []
                     if isinstance(s, dict) and s.get("статус") == "текущий"), {})
        result.append({
            "title": str(q.get("название") or "")[:120],
            "goal": str(q.get("описание") or "")[:160],
            "step": str(step.get("текст") or "")[:180],
            "assigned": str(step.get("поручено") or "")[:60],
        })
    if actor:
        result.sort(key=lambda item: item["assigned"] != actor)
    return result[:limit]


def journal_brief(rows, conflict, memberships, *, actor=""):
    """Keep active objectives and personal standing without the event log."""
    fields = ("тип", "ставки", "противодействие", "прогресс", "раунды", "статус")
    return {
        "quests": scene_brief(rows, actor=actor),
        "conflict": {key: conflict[key] for key in fields if key in conflict},
        "memberships": {
            group: {key: row[key] for key in ("rank", "merits") if key in row}
            for group, row in list(memberships.items())[:24]
        },
    }


def prompt(party, limit: int = 6) -> str:
    heal_closed(party)
    data = [q for q in items(party) if q.get("статус") == ACTIVE]
    if not data:
        return ""
    rows = ["ЖУРНАЛ ЗАДАНИЙ (не теряй цели и не отмечай выполнение без события):"]
    for q in data[-limit:]:
        line = f"— {q.get('название')}: {q.get('описание') or 'без описания'}"
        stages = q.get("этапы") or []
        cur = next((s for s in stages if s.get("статус") == "текущий"), None)
        current = cur.get("текст") if cur else None
        if cur is not None and current:
            line += f"; текущий этап: {current}"
            if cur.get("поручено"):
                line += (f" — ПОРУЧЕНО: {cur['поручено']} делает это сам; "
                         "результат принесёт он (рапорт, звонок)")
        elif stages:
            left = [s.get("текст") for s in stages if s.get("статус") == "ожидает"]
            if left:
                line += "; далее: " + " → ".join(left[:3])
        rows.append(line)
    rows.append("Сдвигай задание только после реально сыгранного события. Не выполняй цель за игрока; провал тоже допустим, если мир к нему привёл.")
    rows.append("Записи: этап сыгран — «задание: шаг Название»; всё сделано — "
                "«задание: + Название»; провал — «задание: ! Название»; этап "
                "делает знакомый — «задание: поручить Название | Кто»; новое — "
                "«задание: Название | суть | этап; этап». Сыгранный этап код "
                "замечает и сам, по прозе.")
    return "\n".join(rows)


def player_lines(party) -> list[str]:
    return [f"{q.get('название')} — {q.get('статус')}" for q in items(party)
            if q.get("статус") == ACTIVE]


def _current(data):
    for quest in data:
        if quest.get("статус") == ACTIVE:
            step = next((s for s in quest.get("этапы") or []
                         if isinstance(s, dict) and s.get("статус") == "текущий"), None)
            if step and isinstance(step.get("текст"), str):
                yield quest, step


def assign_spoken(party, listener: str, said: str) -> None:
    """Only an explicit order to the actual conversation partner can change a task."""
    data = items(party)
    for clause in quest_language.orders(listener, said):
        matches = [(quest, step) for quest, step in _current(data)
                   if quest_language.order(step["текст"], clause)]
        if len(matches) == 1 and not matches[0][1].get("поручено"):
            quest, step = matches[0]
            step["поручено"] = listener
            quest["обновлено"] = _stamp(party)
            _event(quest, "этап поручен", f"{listener}: {step['текст']}")
            _save(party, data)
            return


def progress(party, prose: str, said: str, block: str = "") -> list[str]:
    """Use a played outcome once, only with matching intent and one unassigned stage."""
    if not said or re.search(r"(?im)^\s*задани\w*\s*:\s*(?:шаг|[+!])", block or ""):
        return []
    intent = said.casefold().replace("ё", "е")
    data = items(party)
    if not data:
        return []
    history = party.state.get("history") or [{}]
    actor = history[-1].get("actor", party.state.get("name"))
    others = [name.casefold().replace("ё", "е") for name in (
        *party.state.get("npcs", {}), *party.state.get("heroes", {}), party.state.get("name")
    ) if name and name != actor]
    for sentence in re.split(r"[.!。！;；\n]", prose.casefold().replace("ё", "е")):
        if any(sentence.lstrip().startswith(name) for name in others):
            continue
        matches = [(quest, step) for quest, step in _current(data)
                   if quest_language.confirmed(step["текст"], intent, sentence.strip())]
        if len(matches) != 1 or matches[0][1].get("поручено"):
            continue
        quest, step = matches[0]
        step["статус"] = "готово"
        step["закрыто"] = _stamp(party)
        nxt = next((s for s in quest["этапы"] if s.get("статус") == "ожидает"), None)
        if nxt:
            nxt["статус"] = "текущий"
        quest["обновлено"] = _stamp(party)
        _event(quest, "этап пройден (по прозе)", step["текст"])
        if _save(party, data):
            return [quest["название"]]
        break
    return []
