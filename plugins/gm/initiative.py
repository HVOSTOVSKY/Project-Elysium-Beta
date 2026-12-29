"""Stable seats and a rotating list of combatants able to take a turn."""


def status(state):
    active = state.get("initiative", [])
    return {
        "initiative": active,
        "turn_order": state.get("turn_order") or active,
        "round_no": state.get("round_no") or int(bool(active)),
        "whose_turn": active[0] if active else "",
    }


def finish(state):
    state.update(initiative=[], turn_order=[], round_no=0)


def start(state, order, current="", round_no=1, *, include_foes=False, resuming=False):
    people = {state["name"], *state.get("heroes", {}), *state.get("enemies", {})}
    if (
        state.get("initiative")
        or not order
        or not all(isinstance(n, str) and n in people for n in order)
        or len(set(order)) != len(order)
        or (current and current not in order)
        or type(round_no) is not int
        or round_no < 1
    ):
        raise ValueError("invalid combat order")
    if include_foes:
        enemies = state.get("enemies", {})
        if not any(n in enemies for n in order):
            order = [*order, *(n for n, foe in enemies.items() if foe["hp"] > 0)]
    state.update(
        turn_order=list(order), initiative=[current or order[0]], round_no=round_no
    )
    sync(state)
    if not state["initiative"] and not resuming:
        raise ValueError("not enough combatants")


def sync(state, *, advance=False):
    if not state.get("initiative"):
        return
    previous = status(state)
    seats = previous["turn_order"]
    enemies = state.get("enemies", {})
    actors = {state["name"]: state, **state.get("heroes", {}), **enemies}
    cursor = seats.index(previous["whose_turn"])
    start_at = cursor + int(advance)
    ready = [
        n
        for n in seats[start_at:] + seats[:start_at]
        if actors[n]["hp"] > 0 and not actors[n].get("dead") and not actors[n].get("ward")
    ]
    if (
        all(n in enemies for n in ready)
        or (any(n in enemies for n in seats) and not any(n in enemies for n in ready))
    ):
        finish(state)
        return
    wrapped = seats.index(ready[0]) < start_at
    state.update(
        initiative=ready, turn_order=seats, round_no=previous["round_no"] + int(wrapped)
    )


def upcoming(state):
    """Keep health for the next few combatants in bounded narration prompts."""
    actors = {
        state["name"]: state,
        **state.get("heroes", {}),
        **state.get("enemies", {}),
    }
    return {n: actors[n]["hp"] for n in state.get("initiative", [])[:8]}
