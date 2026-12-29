"""Track faction goals, influence, attitudes, alliances and conflicts."""
from __future__ import annotations

import logging
import re

_log = logging.getLogger("ely.gm.factions")

KEY = "фракции"


def items(party) -> dict[str, dict]:
    raw = party.world().get(KEY) or {}
    return {str(k): dict(v) for k, v in raw.items() if isinstance(v, dict)}


def _save(party, data: dict[str, dict]) -> None:
    world = party.world()
    world[KEY] = data
    party.set_world(world)


def _valid_amount(value: str) -> bool:
    return bool(re.fullmatch(r"[+-]?[0-9]{1,10}", value)) and abs(int(value)) <= 10**9


def record(party, raw: str) -> bool:
    text = (raw or "").strip()
    if not text:
        return False
    bits = [x.strip() for x in text.split("|")]
    mode = bits[0].lower()
    data = items(party)
    if mode in ("событие", "запланировать"):
        if len(bits) < 4:
            return False
        faction, delay, title = bits[1], bits[2], bits[3]
        if faction not in data or not re.fullmatch(r"[0-9]{1,7}", delay) or int(delay) <= 0 or not title:
            return False
        now = party.time_now()
        if now is None:
            return False
        effects = {}
        for bit in bits[4:]:
            key, sep, value = bit.partition(":")
            if key.strip() in ("отношение", "влияние"):
                if not sep or not _valid_amount(value.strip()):
                    return False
                effects[key.strip()] = int(value.strip())
        world = party.world()
        events = list(world.get("события_фракций") or [])
        ids = {row.get("id") for row in events}
        serial = len(events) + 1
        while f"fe-{serial}-{now.total()}" in ids:
            serial += 1
        if len(events) >= 80:
            for index, row in enumerate(events):
                if row.get("статус") in ("выполнено", "отменено"):
                    events.pop(index)
                    break
            else:
                return False
        events.append({"id": f"fe-{serial}-{now.total()}",
                       "фракция": faction, "срок": now.total() + int(delay),
                       "название": title[:200], "эффекты": effects,
                       "статус": "ожидает"})
        world["события_фракций"] = events
        party.set_world(world)
        return True
    if mode in ("отношение", "влияние"):
        if len(bits) < 3:
            return False
        name, amount = bits[1], bits[2]
        if name not in data or not _valid_amount(amount):
            return False
        key = "отношение" if mode == "отношение" else "влияние"
        low, high = (-100, 100) if key == "отношение" else (0, 100)
        data[name][key] = max(low, min(high, int(data[name].get(key, 0)) + int(amount)))
        _save(party, data)
        return True
    if mode in ("союз", "конфликт"):
        if len(bits) < 3:
            return False
        a, b = bits[1], bits[2]
        if a not in data or b not in data or a == b:
            return False
        key = "союзы" if mode == "союз" else "конфликты"
        opposite = "конфликты" if mode == "союз" else "союзы"
        for source, target in ((a, b), (b, a)):
            links = data[source].get(key) or []
            if target not in links and len(links) >= 20:
                return False
        for source, target in ((a, b), (b, a)):
            links = data[source].get(key) or []
            if target not in links:
                data[source][key] = [*links, target]
            data[source][opposite] = [x for x in data[source].get(opposite, []) if x != target]
        _save(party, data)
        return True
    if mode in ("цель", "описание"):
        if len(bits) < 3:
            return False
        name, value = bits[1], bits[2]
        if name not in data:
            return False
        data[name]["цель" if mode == "цель" else "описание"] = value[:240]
        _save(party, data)
        return True
    if mode.startswith("-"):
        name = bits[0][1:].strip()
        if name not in data:
            return False
        data.pop(name)
        state = getattr(party, "state", {})
        for hero in (state, *state.get("heroes", {}).values()):
            hero.get("memberships", {}).pop(name, None)
        world = party.world()
        for event in world.get("события_фракций", []):
            if event["фракция"] == name and event["статус"] == "ожидает":
                event["статус"] = "отменено"
        for f in data.values():
            for key in ("союзы", "конфликты"):
                f[key] = [x for x in f.get(key, []) if x != name]
        world[KEY] = data
        party.set_world(world)
        return True
    name = bits[0][:100]
    if len(name) < 2 or (name not in data and len(data) >= 40):
        return False
    if name in data:
        existing = data[name]
        if len(bits) > 1 and bits[1]:
            existing["описание"] = bits[1][:240]
        if len(bits) > 2 and bits[2]:
            existing["цель"] = bits[2][:240]
    else:
        data[name] = {"описание": bits[1][:240] if len(bits) > 1 else "",
                      "цель": bits[2][:240] if len(bits) > 2 else "",
                      "отношение": 0, "влияние": 50,
                      "союзы": [], "конфликты": [], "известна": True}
    _save(party, data)
    return True


def prompt(party, limit: int = 8) -> str:
    data = items(party)
    if not data:
        return ""
    out = ["ФРАКЦИИ И ИХ ИНТЕРЕСЫ (действуют согласно ресурсам и целям; не меняй отношения без события):"]
    for name, f in list(data.items())[-limit:]:
        row = f"— {name}: влияние {int(f.get('влияние', 50))}/100, отношение к герою {int(f.get('отношение', 0)):+d}"
        if f.get("цель"):
            row += f"; цель: {f['цель']}"
        if f.get("описание"):
            row += f"; {f['описание']}"
        if f.get("союзы"):
            row += "; союзники: " + ", ".join(f["союзы"][:4])
        if f.get("конфликты"):
            row += "; противники: " + ", ".join(f["конфликты"][:4])
        out.append(row)
    scheduled = [e for e in (party.world().get("события_фракций") or []) if e.get("статус") == "ожидает"]
    for event in scheduled[-6:]:
        out.append(f"— Запланировано: {event.get('фракция')} — {event.get('название')} (игровая минута {event.get('срок')}).")
    out.append("Фракционные события должны иметь причину, участников и последствия; не генерируй крупные перевороты каждый ход. Запланированное событие не отменяй и не дублируй: оно срабатывает один раз при достижении срока.")
    return "\n".join(out)


def tick(party, old: int, new: int) -> list[str]:
    """Apply scheduled events once when game time crosses their trigger."""
    if new <= old:
        return []
    world = party.world()
    events = list(world.get("события_фракций") or [])
    if not events:
        return []
    data = items(party)
    notes: list[str] = []
    changed = False
    chronicle: list[str] = []
    for event in events:
        if event.get("статус") != "ожидает" or not old < int(event.get("срок", 0)) <= new:
            continue
        faction = str(event.get("фракция") or "")
        row = data.get(faction)
        if row is None:
            event["статус"] = "отменено"
            changed = True
            continue
        effects = event.get("эффекты") or {}
        if "отношение" in effects:
            row["отношение"] = max(-100, min(100, int(row.get("отношение", 0)) + int(effects["отношение"])))
        if "влияние" in effects:
            row["влияние"] = max(0, min(100, int(row.get("влияние", 50)) + int(effects["влияние"])))
        event["статус"] = "выполнено"
        event["свершилось"] = new
        changed = True
        notes.append(f"Фракция «{faction}»: {event.get('название')}")
        effect_text = ", ".join(f"{k} {int(v):+d}" for k, v in effects.items())
        chronicle.append(f"Фракционное событие: {faction} — {event.get('название')}"
                         + (f" ({effect_text})" if effect_text else ""))
    if changed:
        world[KEY] = data
        world["события_фракций"] = events
        party.set_world(world)
    for line in chronicle:
        try:
            from .chronicle import add

            add(party, line, kind="faction")
        except Exception as error:
            _log.warning("factions: сбой chronicle.add: %s", error)
    return notes
