"""Track shared conflicts across combat, negotiations and other scenes."""
from __future__ import annotations

import logging

_log = logging.getLogger("ely.gm.conflicts")

KEY = "общий_конфликт"
OUTCOMES = {"успех", "частичный успех", "осложнение", "неудача", "отступление"}


def data(party) -> dict:
    raw = (party.world() or {}).get(KEY) or {}
    return dict(raw) if isinstance(raw, dict) else {}


def _save(party, d: dict) -> None:
    def body(world):
        if d:
            world[KEY] = d
        else:
            world.pop(KEY, None)
    gate = getattr(party, "update_world", None)
    if gate is None:
        world = party.world()
        body(world)
        party.set_world(world)
        return
    gate(body)


def record(party, raw: str) -> bool:
    text = (raw or "").strip()
    bits = [x.strip() for x in text.split("|")]
    if not bits or not bits[0]:
        return False
    op = bits[0].lower()
    d = data(party)
    now = party.time_now()
    stamp = {"минута": now.total() if now else None,
             "ход": int((party.world() or {}).get("ходов") or 0)}
    if op in ("начать", "старт"):
        if len(bits) < 3 or not bits[1] or not bits[2]:
            return False
        d = {"тип": bits[1][:60], "ставки": bits[2][:240],
             "противодействие": bits[3][:200] if len(bits) > 3 else "",
             "прогресс": 0, "раунды": 0, "статус": "активен",
             "история": [], "создано": stamp}
        _save(party, d)
        return True
    if not d or d.get("статус") != "активен":
        return False
    if op in ("шаг", "исход") and len(bits) >= 2:
        outcome = bits[1].lower()
        if outcome not in OUTCOMES:
            return False
        delta = {"успех": 25, "частичный успех": 12,
                 "осложнение": -5, "неудача": -20,
                 "отступление": 0}[outcome]
        d["прогресс"] = max(0, min(100, int(d.get("прогресс", 0)) + delta))
        d["раунды"] = int(d.get("раунды", 0)) + 1
        row = {"исход": outcome, "последствие": bits[2][:240] if len(bits) > 2 else "", **stamp}
        d["история"] = (list(d.get("история") or []) + [row])[-20:]
        if d["прогресс"] >= 100:
            d["статус"] = "успех"
        elif outcome == "отступление":
            d["статус"] = "отступление"
        _save(party, d)
        return True
    if op in ("завершить", "закрыть") and len(bits) > 1:
        outcome = bits[1].lower()
        if outcome not in ("успех", "провал", "отступление", "ничья"):
            return False
        d["статус"] = outcome
        d["итог"] = bits[2][:240] if len(bits) > 2 else ""
        d["история"] = (list(d.get("история") or []) + [{"исход": outcome, "последствие": d["итог"], **stamp}])[-20:]
        _save(party, d)
        return True
    if op == "сбросить":
        _save(party, {})
        return True
    return False


def prompt(party) -> str:
    d = data(party)
    if not d:
        return ""
    out = [f"ОБЩИЙ КОНФЛИКТ [{d.get('статус')}]: {d.get('тип')}; прогресс стороны героя {int(d.get('прогресс', 0))}/100; шагов {int(d.get('раунды', 0))}.",
           "Ставки: " + str(d.get("ставки") or "не заданы")]
    if d.get("противодействие"):
        out.append("Противодействие: " + d["противодействие"])
    for row in (d.get("история") or [])[-4:]:
        out.append(f"— {row.get('исход')}: {row.get('последствие') or 'без отдельного последствия'}")
    return "\n".join(out)


def rules(party) -> str:
    """Explain the common conflict rules to the narrator."""
    return ("КОНФЛИКТЫ: для существенной погони, переговоров, состязания или "
            "социального противостояния — «конфликт: начать | тип | ставки | "
            "противодействие»; мелкие разговоры трека не заводят. Проверка "
            "judge двигает трек кодом — второй шаг за тот же бросок не пиши; "
            "без броска — «конфликт: шаг | успех/частичный успех/осложнение/"
            "неудача/отступление | последствие». Частичный успех имеет цену, "
            "осложнение меняет ситуацию, прогресс — не победа до 100.")


def apply_check(party, check) -> bool:
    """Link a completed judge.py check to the active conflict."""
    d = data(party)
    if not d or d.get("статус") != "активен":
        return False
    if getattr(check, "skill", "") and not getattr(check, "risky", False):
        return False
    roll = getattr(check, "outcome", None)
    if roll is None:
        return False
    now = party.time_now()
    world = party.world() or {}
    signature = f"{int(world.get('ходов') or 0)}|{now.total() if now else ''}|{getattr(check, 'hero', '')}|{getattr(check, 'trait', '')}|{getattr(roll, 'record', '')}|{getattr(roll, 'total', 0)}|{getattr(roll, 'target', 0)}"
    if d.get("последняя_проверка") == signature:
        return False
    if getattr(roll, "critical", False) or getattr(roll, "success", False):
        outcome = "успех"
    elif int(getattr(roll, "total", 0)) >= int(getattr(roll, "target", 0)) - 3:
        outcome = "частичный успех"
    elif getattr(roll, "is_fail", False):
        outcome = "неудача"
    else:
        outcome = "осложнение"
    if not record(party, f"шаг | {outcome} | Проверка {getattr(check, 'trait', '')}: {getattr(roll, 'as_text', lambda: '')()}"):
        return False
    updated = data(party)
    updated["последняя_проверка"] = signature
    _save(party, updated)
    try:
        from .chronicle import add
        add(party, f"Конфликт «{updated.get('тип')}»: {outcome}", kind="conflict")
    except Exception as error:
        _log.warning("conflicts: сбой chronicle.add: %s", error)
    return True
