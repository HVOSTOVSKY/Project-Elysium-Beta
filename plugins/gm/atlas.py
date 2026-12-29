"""Directed campaign paths and location records shared by all clients."""

from . import roads
from .campaigns import checked, public
from .roads import location


def resolve(s, value):
    """Prefer an exact saved spelling and never guess between legacy names."""
    key = location(value)
    names = known(s)
    if key in names:
        return key
    folded = key.casefold()
    matches = [n for n in names if n.casefold() == folded]
    if len(matches) > 1:
        raise ValueError("ambiguous location")
    return matches[0] if matches else key


def put(s, name, about="", ways="", faction="", been=False, *, replace=False):
    name = resolve(s, name)
    if type(been) is not bool:
        raise ValueError("invalid visit flag")
    graph = s.setdefault("map", {})
    row = dict(graph.get(name, {}))
    for field, value in (("about", about), ("faction", faction)):
        value = public(checked(value))
        if value or field not in row or replace:
            row[field] = value
    if not isinstance(ways, str):
        raise ValueError("invalid exits")
    ways = public(checked(ways.replace("\n", ","), 1400))
    if ways or "exits" not in row or replace:
        if replace:
            for old in row.get("exits", []):
                s["ledger"].get(roads.KEY, {}).pop(roads.edge(name, old), None)
        exits = []
        for raw in ways.split(",") if ways else ():
            dest = resolve(s, roads.split_exit(s, name, raw))
            if dest.casefold() == name.casefold():
                raise ValueError("invalid exit")
            if not any(dest.casefold() == old.casefold() for old in exits):
                exits.append(dest)
        if not replace:
            exits = list(dict.fromkeys([*row.get("exits", []), *exits]))
        if name in exits or len(exits) > 32:
            raise ValueError("invalid exits")
        row["exits"] = exits
    row["visited"] = bool(
        been or row.get("visited") or name == s["location"] or name in s["places"]
    )
    if row["visited"] and name not in s["places"]:
        s["places"].append(name)
    graph[name] = row
    return name, row


def edit(s, data):
    if s.get("initiative"):
        raise ValueError("combat in progress")
    if data["op"] == "map_free":
        if type(data.get("value")) is not bool:
            raise ValueError("expected boolean")
        s["map_free"] = data["value"]
        return "map_free"
    pieces = [p.strip() for p in checked(data.get("value"), 2200).split("|")]
    if "name" in data:
        key = resolve(s, data["name"])
        if key not in known(s):
            raise ValueError("unknown location")
    else:
        key = resolve(s, pieces.pop(0))
    if len(pieces) > 3:
        raise ValueError("too many map fields")
    previous = s.get("map", {}).get(key, {})
    about, ways, faction = (
        pieces
        + [
            previous.get("about", ""),
            ", ".join(roads.exits(s, key)),
            previous.get("faction", ""),
        ][len(pieces) :]
    )
    put(s, key, about, ways, faction, replace=True)
    return key


def known(s):
    graph = s.get("map", {})
    rows = dict.fromkeys([s["location"], *s["places"], *graph])
    for info in graph.values():
        for target in info.get("exits", ()):
            rows.setdefault(target, None)
    return list(rows)


def visited(s):
    return list(
        dict.fromkeys(
            [
                *s["places"],
                s["location"],
                *(k for k, v in s.get("map", {}).items() if v.get("visited")),
            ]
        )
    )


def describe(s, lines):
    here = s["location"]
    graph = s.get("map", {})
    current = graph.get(here, {})
    actions = s.get("actions", [])
    names = known(s)
    return {
        "name": here,
        "about": current.get("about", ""),
        "faction": current.get("faction", ""),
        "ways": current.get("exits", []),
        "known": names,
        "visited": visited(s),
        **roads.plan(s, names, lines),
        "leave_ok": "travel" in actions,
        "errands_ok": all(k in actions for k in ("shop", "jobhunt", "try")),
    }


def editor(s):
    rows = []
    for key in known(s):
        site = s.get("map", {}).get(key, {})
        rows.append(
            {
                "name": key,
                "value": " | ".join(
                    [
                        site.get("about", ""),
                        ", ".join(roads.exits(s, key)),
                        site.get("faction", ""),
                    ]
                ),
            }
        )
    return rows
