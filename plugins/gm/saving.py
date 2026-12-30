"""Validate saved worlds and bound interactive waits without replaying moves."""

import json
import math
import sqlite3
from contextlib import contextmanager
from functools import wraps


def decode_world(raw: bytes, revision: int | None = None) -> tuple[str, dict | None]:
    """Keep exact text for conditional writes. Only restore points lack a current revision."""
    try:
        source = raw.decode("utf-8")
        state = json.loads(
            source,
            parse_float=_finite,
            parse_constant=_finite,
            object_pairs_hook=_unique_fields,
        )
        # Escaped lone surrogates survive JSON decoding but fail on SQLite/HTTP output.
        if "\\ud" in source or "\\uD" in source:
            json.dumps(state, ensure_ascii=False).encode("utf-8")
        if not isinstance(state, dict) or not _valid_world(state, revision):
            return "", None
    except (ValueError, RecursionError, OverflowError):
        return "", None
    if state.get("mode") == "open":
        # Older worlds predate per-party seeds and timestamps. Use the simulation
        # and session defaults in memory, retaining the original text for CAS.
        state.setdefault("seed", state["world"])
        state.setdefault("created_at", 0)
        state.setdefault("minute", 0)
    return source, state


def _unique_fields(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate world field")
    return obj


def _finite(token):
    value = float(token)
    if not math.isfinite(value):
        raise ValueError("non-finite world value")
    return value


def _valid_actor(actor):
    if not isinstance(actor, dict) or type(actor.get("hp")) is not int:
        return False
    if type(actor.get("max_hp")) is not int:
        return False
    bag = actor.get("bag")
    return isinstance(bag, dict) and all(type(count) is int for count in bag.values())


def _integers(data, fields):
    return isinstance(data, dict) and all(type(data.get(key)) is int for key in fields)


def _valid_classic(state, history):
    # Salt Ward has fixed supplies and factions. Its history has no turn numbers.
    enemy = state.get("enemy", False)
    if enemy is not None and not (
        _integers(enemy, ("hp", "dc", "damage")) and isinstance(enemy.get("kind"), str)
    ):
        return False
    return (
        not any(
            key in state for key in ("actions", "dialogue", "market_price", "revision")
        )
        and _integers(
            state,
            (
                "weapon",
                "danger",
                "clues",
                "rescued",
                "exhaustion",
                "heat",
                "trauma",
                "dependence",
            ),
        )
        and _integers(state["bag"], ("bandage", "ration", "ember"))
        and _integers(state.get("factions"), ("ward", "watch", "smugglers"))
        and isinstance(state.get("crisis"), str)
        and isinstance(state.get("events"), list)
        and all(isinstance(event, str) for event in state["events"])
        and all(isinstance(row, dict) for row in history)
    )


def _valid_world(state, revision):
    turn = state.get("turn")
    if type(turn) is not int or turn < 0 or (revision is not None and turn != revision):
        return False
    if type(state.get("hour")) is not int or type(state.get("minute", 0)) is not int:
        return False
    created = state.get("created_at", 0)
    # Some campaigns use an opaque lifetime token in place of a timestamp.
    if not isinstance(created, str) and (
        type(created) not in (float, int) or not math.isfinite(created)
    ):
        return False
    for value in (
        state.get("name"),
        state.get("ended"),
        state.get("title", ""),
        state.get("world", ""),
        state.get("location", ""),
    ):
        if not isinstance(value, str):
            return False
    if not _valid_actor(state) or not _integers(
        state, ("bleed", "illness", "hunger", "coins", "reputation", "level", "xp")
    ):
        return False
    if (
        not isinstance(state.get("wounds"), list)
        or type(state.get("custody")) is not bool
    ):
        return False
    history = state.get("history")
    if not isinstance(history, list) or not isinstance(state.get("role"), str):
        return False
    if state.get("mode") != "open":
        return _valid_classic(state, history)
    if not all(
        isinstance(state.get(k), str)
        for k in ("world", "location", "premise", "tone", "last")
    ):
        return False
    if type(state.get("seed", "")) not in (str, int):
        return False
    places = state.get("places")
    if not isinstance(places, list) or not all(
        isinstance(place, str) for place in places
    ):
        return False
    if not isinstance(state.get("ledger"), dict):
        return False
    if "pending_scene" in state:
        pending = state["pending_scene"]
        # A retry writes into the last action. After undo that action can keep
        # its original journal number while the pending revision moves forward.
        if (
            not history
            or not isinstance(pending, dict)
            or type(pending.get("turn")) is not int
            or pending["turn"] != turn
            or type(pending.get("progress", False)) is not bool
            or type(pending.get("observe", False)) is not bool
        ):
            return False
    npcs = state.get("npcs")
    if not isinstance(npcs, dict) or not all(
        isinstance(v, dict) for v in npcs.values()
    ):
        return False
    # Selecting a hero swaps the lead into this mapping under the lead's own name.
    heroes = state.get("heroes", {})
    if not isinstance(heroes, dict) or state["name"] in heroes:
        return False
    for name, hero in heroes.items():
        if not name or not _valid_actor(hero) or hero.get("name") != name:
            return False
    return _valid_history(history, turn, restore=revision is None)


def _valid_history(history, turn, *, restore):
    previous = 0
    for entry in history:
        if not isinstance(entry, dict):
            return False
        # Live stories can split one turn across entries. Undo needs unique journal IDs.
        number = entry.get("turn")
        if type(number) is not int or not 0 < number <= turn:
            return False
        if number < previous or (restore and number == previous):
            return False
        previous = number
        if not all(isinstance(entry.get(k), str) for k in ("action", "text")):
            return False
        if not isinstance(entry.get("actor", ""), str):
            return False
        if any(type(entry.get(k, 0)) is not int for k in ("hour", "minute")):
            return False
    return True


class _StaleSnapshot(ValueError):
    def __init__(self):
        super().__init__("stale")


class SaveBusy(ValueError):
    def __init__(self):
        super().__init__("save_busy")


@contextmanager
def saving(db, label):
    try:
        with db.busy_limit(400), db.transaction(label) as transaction:
            yield transaction
    except sqlite3.OperationalError as exc:
        code = getattr(exc, "sqlite_errorcode", 0)
        # A concurrent WAL commit invalidates the reader's conditional write.
        if code == sqlite3.SQLITE_BUSY_SNAPSHOT and label in {"gm.sheet", "gm.turn", "gm.rewind"}:
            raise _StaleSnapshot() from exc
        if (code & 255) not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise
        raise SaveBusy() from exc


def json_write(fn):
    @wraps(fn)
    def call(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (_StaleSnapshot, SaveBusy) as exc:
            return json.dumps({"error": str(exc)})

    return call
