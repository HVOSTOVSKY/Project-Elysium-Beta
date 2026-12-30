"""Render recorded actions in the reader's language without rewriting the campaign."""

import json

from . import chronicle

BATTLE_EVENTS = {"gm_enemy", "gm_combat", "_start_order", "gm_turn", "gm_combat_end"}


def battle_event(action, value, labels):
    if action == "gm_combat_end":
        return labels["battle_end"]
    try:
        data = json.loads(value)
    except (ValueError, RecursionError):
        data = None
    if action == "gm_enemy":
        if isinstance(data, dict) and len(data) == 1:
            name = next(iter(data))
            if isinstance(data[name], dict) and data[name].get("name") == name:
                return labels["foe"].format(name=name)
        return labels["opponents"]
    if not isinstance(data, list) or not all(isinstance(n, str) and n.strip() for n in data):
        return labels["order_updated"]
    if action == "gm_turn":
        return labels["next_turn"].format(name=data[0]) if data else labels["battle_end"]
    order = " → ".join(data)
    return f"{labels['battle_start']} · {order}" if order else labels["battle_start"]


NAMED = {"gm_npc", "gm_place", "gm_clock", "gm_skill", "gm_thing"}
FIELDS = {
    "gm_scene": "цель", "gm_title": "title", "gm_use": "used",
    "gm_body": "hero", "gm_backstory": "hero", "gm_revive": "name",
    "gm_look": "name", "gm_form": "name", "gm_resources": "name", "gm_item": "name",
}
PANEL = {
    "story", "money", "hp", "mana", "habit", "canon_confirm", "canon_pin",
    "canon_reopen", "canon_dispute", "canon_cancel", "canon_remove",
}
TABLE = BATTLE_EVENTS | NAMED | FIELDS.keys() | {
    "_join", "gm_hero", "panel_change", "_mode", "gm_traits", "gm_freeplay",
    "gm_attack", "gm_damage", "gm_roll", "gm_check", "gm_death_save", "gm_enemies_clear",
}


def line(*parts):
    return " · ".join(str(v) for v in parts if type(v) is int or (isinstance(v, str) and v.strip()))


def payload(value):
    try:
        data = json.loads(value)
        return data if isinstance(data, dict) else {}
    except (ValueError, RecursionError):
        return {}


def named_entry(value, data):
    if len(data) == 1:
        name, detail = next(iter(data.items()))
        if isinstance(detail, dict):
            return name, detail
    # The chronicle keeps 300 characters, history 600. Read only the complete
    # outer key of a clipped card. Its contents can include private notes.
    if len(value) in (300, 600) and value.startswith('{"'):
        try:
            key, end = json.JSONDecoder().raw_decode(value, 1)
            if value[end:].startswith(": {"):
                return key, {}
        except ValueError:
            pass
    return "", {}


def event_text(action, value, labels):
    if action not in TABLE:
        return value
    text = _table_text(action, value, labels)
    # A readable world can contain a second layer of JSON with a broken name.
    # Keep the event, using its localized caption without the unreadable detail.
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return _table_text(action, "", labels)
    return text


def _table_text(action, value, labels):
    if action in BATTLE_EVENTS:
        return battle_event(action, value, labels)
    if action == "panel_change":
        return labels[value] if value in PANEL else value
    data = payload(value)
    if action in ("_join", "gm_hero"):
        name = data.get("name")
        if isinstance(name, str) and name.strip():
            return labels["roster_name"].format(name=name)
        return labels["roster"]
    label = labels["gm_freeplay" if action == "_mode" else action]
    if action in NAMED:
        name, detail = named_entry(value, data)
        if action == "gm_clock" and all(type(detail.get(k)) is int for k in ("progress", "size")):
            return line(label, name, f"{detail['progress']}/{detail['size']}")
        return line(label, name)
    if action in FIELDS:
        return line(label, data.get(FIELDS[action]))
    if action in {"gm_roll", "gm_check", "gm_death_save"}:
        passed = data.get("stood" if action == "gm_death_save" else "success")
        result = labels["passed" if passed else "failed"] if isinstance(passed, bool) else ""
        total, target = data.get("total"), data.get("target")
        score = f"{total}/{target}" if type(total) is int and type(target) is int else total
        return line(label, data.get("who"), data.get("why"), data.get("record"), score, result)
    if action == "gm_attack":
        who, target = data.get("who"), data.get("target")
        if isinstance(who, str) and isinstance(target, str):
            return line(label, f"{who} → {target}", labels["damage"], data.get("damage"),
                        labels["gm_damage"], data.get("hp"))
    if action == "gm_damage":
        return line(label, data.get("who"), data.get("hp"))
    return label


def last_event(s, labels):
    last = s["last"]
    for row in reversed(s["history"]):
        if "minute" in row:
            return last
        if row["action"] == "gm_note":
            continue
        if last == row.get("text"):
            return event_text(row["action"], last, labels)
        break
    return last


def public_event(row, labels):
    item = dict(row)
    action = row["action"]
    if "minute" not in row and action in TABLE:
        item["caption"] = labels["update"]
        item["text"] = event_text(action, row.get("text", ""), labels)
    return item


def timeline(s, labels):
    from .campaigns import Party

    recent = [
        event_text(e.get("тип"), e["текст"], labels)
        for e in chronicle.items(Party(s))
        if e.get("видимость") != "тайно" and e.get("тип") != "gm_note"
        and isinstance(e.get("текст"), str)
    ]
    history = []
    visible = []
    for row in s["history"]:
        action = row["action"]
        item = public_event(row, labels)
        # Player turns have a minute stamp, even when the message is a tool name.
        history.append(item)
        if "minute" not in row and action == "gm_note":
            item["text"] = ""
            continue
        visible.append(item)
    return {
        "last": last_event(s, labels),
        "history": history,
        "chronicle": recent[-8:],
        "log": [h["text"] for h in visible[-20:]],
    }
