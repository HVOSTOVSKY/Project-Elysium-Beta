"""Select visible campaign events and freeze the composition at the time of the turn."""

import secrets
from pathlib import Path
from urllib.parse import quote

from . import scene_runtime
from .portrait import describe, nearby
from .portrait import frame as compose

GAP_TURNS = 8
REPEAT_TURNS = 30
QUEUE_MAX = 6
DRAWN_MAX = 40


def actors(state):
    return {state["name"]: state, **state.get("heroes", {})}


def composition(state):
    here = state["location"]
    near = sorted(
        name
        for name in state.get("npcs", {})
        if scene_runtime.present(state, name)
    )[:3]
    return [here, near]


def compose_frame(state, who="", direction=""):
    cast = actors(state)
    if who:
        subject = describe(who, cast[who])
    else:
        subject = "; ".join(describe(n, h) for n, h in list(cast.items())[:4])
        _, near = composition(state)
        if others := nearby(state, near):
            subject += "; nearby: " + others
    return compose(state, who, subject, direction)


def enqueue(data, state, who="", reason=""):
    place, near = composition(state)
    identity = ["portrait", who] if who else ["scene", place, near]
    queue = [q for q in data.get("queue", []) if q["identity"] != identity]
    seed = next(
        (f["seed"] for f in reversed(data.get("drawn", [])) if who and f["who"] == who),
        0,
    )
    frame = {
        "id": secrets.token_hex(12),
        "turn": state["turn"],
        "identity": identity,
        "who": who,
        "anchor": who or state["name"],
        "place": place,
        "reason": reason,
        **compose_frame(state, who, reason),
        "seed": seed or secrets.randbelow(2**31 - 1) + 1,
    }
    data["queue"] = [*queue, frame][-QUEUE_MAX:]


def capture(data, old, state):
    if state.get("awaiting_hero") or state.get("ended"):
        return
    cast = actors(state)
    before = actors(old)
    changed = [
        n
        for n, h in cast.items()
        if not data.get("started")
        or n not in before
        or describe(n, h) != describe(n, before[n])
    ]
    data["started"] = True
    reasons = []
    for name in changed:
        enqueue(data, state, name)
    if changed:
        reasons.append("party members together")
    met = sorted(set(state["npcs"]) - set(old["npcs"]))
    if met:
        reasons.append("meeting " + met[0])
    if any(
        bool(h.get("ward")) != bool(before.get(n, {}).get("ward"))
        for n, h in cast.items()
    ):
        reasons.append("medical care")
    earned = [
        title
        for title in state.get("achievements", [])
        if title not in old.get("achievements", [])
    ]
    if earned:
        reasons.append("celebrating " + ", ".join(earned[:2]))
    elif state.get("level", 1) > old.get("level", 1):
        reasons.append("celebrating a milestone")
    turn = state["turn"]
    place, near = composition(state)
    previous = data.setdefault("place", old["location"])
    if turn - data.get("last", 0) >= GAP_TURNS:
        if place != previous:
            data["place"] = place
            reasons.append("arrival")
        elif state.get("initiative") or state.get("enemy"):
            reasons.append("battle")
        elif not reasons:
            return
        if not changed and not met and reasons in (["arrival"], ["battle"]):
            if any(
                f["identity"] == ["scene", place, near]
                and turn - f["turn"] < REPEAT_TURNS
                for f in data.get("drawn", [])
            ):
                return
    if reasons:
        enqueue(data, state, reason=", ".join(reasons))
        data["last"] = turn


def output(root, filename):
    path = Path(filename)
    if not path.is_absolute() or path.suffix.lower() not in {
        ".png",
        ".jpg",
        ".jpeg",
        ".webp",
    }:
        return None
    try:
        if (
            path.is_symlink()
            or not path.is_file()
            or path.stat().st_size == 0
            or path.resolve().parent != root.resolve()
            or path.name.startswith(".")
            or "/" in path.name
            or "\\" in path.name
        ):
            return None
    except (OSError, RuntimeError, ValueError):
        return None
    return path.name


def with_references(data, frames, root):
    portraits = {}
    for f in data.get("drawn", []):
        if f["who"] and output(root, root / f["file"]):
            portraits[f["who"]] = str(root / f["file"])
    for f in frames:
        path = portraits.get(f["anchor"])
        if path:
            yield {**f, "reference": path, "denoise": 0.40 if f["who"] else 0.68}
        else:
            yield f


def gallery(data, root):
    cards = []
    for frame in reversed(data.get("drawn", [])):
        name = output(root, root / frame["file"])
        if name:
            cards.append(
                {
                    "id": frame["id"],
                    "label": frame["who"] or frame["place"],
                    "turn": frame["turn"],
                    "url": "/img/" + quote(name),
                    "who": frame["who"],
                }
            )
    return cards
