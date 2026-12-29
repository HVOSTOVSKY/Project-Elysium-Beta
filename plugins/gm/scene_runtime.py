"""Track the state of the current story episode."""
from __future__ import annotations

from . import presence, visits

KEY = "эпизод"
PHASES = {"вход", "развитие", "осложнение", "кульминация", "развязка"}

def data(party) -> dict:
    raw = (party.world() or {}).get(KEY) or {}
    return dict(raw) if isinstance(raw, dict) else {}

def _save(party, value: dict) -> None:

    def body(world):
        if value:
            world[KEY] = value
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
    if not text:
        return False
    parts = [x.strip() for x in text.split("|")]
    op = parts[0].lower()
    state = data(party)
    now = party.time_now()
    stamp = {"минута": now.total() if now else None,
             "ход": int((party.world() or {}).get("ходов") or 0)}
    if op in ("начать", "старт", "новый"):
        if len(parts) < 3 or not parts[1] or not parts[2]:
            return False
        participants = [x.strip() for x in (parts[3] if len(parts) > 3 else "").split(",") if x.strip()]
        state = {"тип": parts[1][:60], "цель": parts[2][:240],
                 "участники": participants[:12],
                 "ставки": parts[4][:240] if len(parts) > 4 else "",
                 "фаза": "вход", "напряжение": 20, "статус": "активен",
                 "создано": stamp, "обновлено": stamp, "история": []}
        _save(party, state)
        return True
    if not state or state.get("статус") != "активен":
        return False
    if op in ("цель", "ставки") and len(parts) > 1 and parts[1]:
        state["цель" if op == "цель" else "ставки"] = parts[1][:240]
    elif op in ("фаза", "этап") and len(parts) > 1 and parts[1].lower() in PHASES:
        state["фаза"] = parts[1].lower()
    elif op in ("напряжение", "темп") and len(parts) > 1:
        try:
            raw_value = parts[1]
            if raw_value.startswith(("+", "-")):
                value = int(state.get("напряжение", 20)) + int(raw_value)
            else:
                value = int(raw_value)
        except ValueError:
            return False
        state["напряжение"] = max(0, min(100, value))
    elif op in ("участники", "добавить участника") and len(parts) > 1:
        names = [x.strip() for x in parts[1].split(",") if x.strip()]
        state["участники"] = list(dict.fromkeys(list(state.get("участники") or []) + names))[:12]
    elif op == "закрыть":
        state["статус"] = "завершён"
        state["итог"] = parts[1][:240] if len(parts) > 1 else "завершён"
        state["фаза"] = "развязка"
    elif op == "сбросить":
        _save(party, {})
        return True
    else:
        return False
    state["обновлено"] = stamp
    hist = list(state.get("история") or [])
    hist.append({"операция": op, "значение": " | ".join(parts[1:])[:180], **stamp})
    state["история"] = hist[-20:]
    _save(party, state)
    return True

def prompt(party) -> str:
    s = data(party)
    if not s:
        return ""
    out = [f"ТЕКУЩИЙ ЭПИЗОД [{s.get('статус', 'активен')}]: {s.get('тип', 'сцена')}; фаза: {s.get('фаза', 'вход')}; напряжение {int(s.get('напряжение', 20))}/100.",
           f"Цель сцены: {s.get('цель', 'не задана')}"]
    if s.get("участники"):
        out.append("Участники: " + ", ".join(s["участники"]))
    if s.get("ставки"):
        out.append("Ставки: " + s["ставки"])
    if s.get("итог"):
        out.append("Итог: " + s["итог"])
    return "\n".join(out)

def rules(party) -> str:

    return ("ЭПИЗОДЫ: для значимой сцены с целью и ставками — «эпизод: начать | "
            "тип | цель | участники | ставки»; фазу и напряжение меняй только "
            "событием, не механически каждый ход; закрывай запись, когда цель "
            "достигнута, сорвана или сцена естественно кончилась. Не заводи "
            "эпизод на каждый бытовой обмен репликами.")


def company(state):
    cast = state.get("company")
    if cast is None or cast["place"] != state["location"]:
        return None
    return [name for name in cast["names"] if available(state, name)]


def available(state, name):
    npc = state["npcs"].get(name)
    return bool(npc and name not in state.get("absent", {}) and not npc.get("dead") and npc["location"] == state["location"])


def present(state, name):
    group = company(state)
    return available(state, name) if group is None else name in group


def set_company(state, arg, labels):
    op, _, who = arg.partition("|")
    absent = state.get("absent", {})
    if arg == "clear" and absent:
        for name in absent:
            presence.clear_trip(state, name)
        state.pop("absent")
        return labels["clear"]
    if op in ("gone", "far", "back"):
        valid = who in absent if op == "back" else available(state, who)
        if not valid:
            raise ValueError("invalid presence change")
        if (row := visits.active(state, who)) and op != "back":
            visits.finish(state, row, state["hour"] * 60 + state.get("minute", 0), op)
        else:
            presence.change(state, who, op)
        return labels[op].format(name=who)
    if arg == "auto":
        state.pop("company", None)
        return labels["auto"]
    if arg == "none":
        names = []
    else:
        if not available(state, who):
            raise ValueError("absent character")
        names = company(state)
        if op == "only":
            names = [who]
        elif op == "add" and names is not None and who not in names and len(names) < 6:
            names.append(who)
        elif op == "remove" and names is not None and who in names:
            names.remove(who)
        else:
            raise ValueError("invalid scene change")
    for gone in set(company(state) or ()) - set(names):
        state["npcs"][gone].pop("pose", None)
    presence.sight(state, names)
    state["company"] = {"place": state["location"], "names": names}
    return ", ".join(names) or labels["none"]
