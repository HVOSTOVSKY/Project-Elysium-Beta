"""Revision-bound access to a campaign's player cards and directed travel map."""

import json


def describe_map(panel, labels, destination=""):
    place = panel["place"]
    if destination:
        if destination == place["name"]:
            return destination
        path = place["routes"].get(destination)
        offers = place.get("trips", {}).get(destination, {})
        if not path and not offers:
            return labels["no_route"]
        summary = " → ".join([place["name"], *(path or [destination])])
        return "\n".join([summary, *(f"{row['label']} · {mode}" for mode, row in offers.items())])
    rows = [labels["btn_map"] + " · " + place["name"]]
    visited = set(place["visited"])
    for site in panel["edit"]["locations"]:
        key = site["name"]
        detail = site["value"].rstrip(" |")
        rows.append(
            ("✓ " if key in visited else "○ ")
            + key
            + (" · " + detail if detail else "")
        )
    return "\n".join(rows)[:3200]


def describe_person(panel, labels, who=""):
    entries = panel["people"]["npcs"]
    if not who:
        names = [
            ("● " if n["near"] else "○ ") + n["name"] + " · " + n["place"]
            for n in entries
        ]
        return labels["btn_people"] + "\n" + "\n".join(names)[:3050]
    for n in entries:
        if n["name"] == who:
            return "\n".join(n["card"])[:3500]
    return labels["invalid"]


def world_command(gm, command, labels, menu):
    head, sep, body = command.partition("|")
    parts = head.strip().split(maxsplit=2)
    if len(parts) < 2:
        return labels["person_hint" if parts[0] == "person" else "map_hint"]
    verb, key = parts[:2]
    who = parts[2] if len(parts) > 2 else ""
    state = json.loads(gm.gm_state(key))
    if "error" in state:
        return labels[state["error"]]
    if state.get("mode") != "open":
        return labels["invalid"]
    if sep:
        if verb == "map" and not who:
            edit = {"op": "map_place", "value": body.strip()}
        elif verb == "person" and who:
            field, bar, value = body.partition("|")
            if not bar:
                return labels["person_hint"]
            edit = {
                "op": "npccard",
                "name": who,
                "field": field.strip(),
                "value": value.strip(),
            }
        else:
            return labels["invalid"]
        try:
            changed = gm.panel_action(key, state["revision"], "edit", edit)
        except ValueError:
            return labels["invalid"]
        state = json.loads(gm.gm_state(key))
        if state.get("revision") != changed["revision"]:
            return labels["stale"]
    if menu:
        menu.scene(key, state)
    view = gm.panel_view(state, state)
    if verb == "person":
        result = describe_person(view, labels, who)
        return result if menu or who else result + "\n\n" + labels["person_hint"]
    if verb == "route" and not who:
        return labels["map_hint"]
    result = describe_map(view, labels, who)
    return result if menu or who else result + "\n\n" + labels["map_hint"]
