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
        state = json.loads(source)
        if not isinstance(state, dict) or not _valid_world(state, revision):
            return "", None
    except (ValueError, RecursionError, OverflowError):
        return "", None
    return source, state


def _valid_world(state, revision):
    turn = state.get("turn")
    if type(turn) is not int or turn < 0 or (revision is not None and turn != revision):
        return False
    if type(state.get("hour")) is not int or type(state.get("minute", 0)) is not int:
        return False
    created = state.get("created_at", 0)
    # Some campaigns use an opaque lifetime token in place of a timestamp.
    if isinstance(created, str):
        created.encode("utf-8")
    elif type(created) not in (float, int) or not math.isfinite(created):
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
        value.encode("utf-8")
    if not isinstance(state.get("bag"), dict):
        return False
    history = state.get("history")
    if not isinstance(history, list):
        return False
    if state.get("mode") != "open":
        # Salt Ward logs have no per-entry turn or narration.
        return all(isinstance(row, dict) for row in history)
    if not all(k in state for k in ("world", "location", "npcs")):
        return False
    if not isinstance(state.get("ledger"), dict) or not isinstance(
        state.get("pending_scene", {}), dict
    ):
        return False
    for key in ("heroes", "npcs"):
        group = state.get(key, {})
        if not isinstance(group, dict) or not all(
            isinstance(v, dict) for v in group.values()
        ):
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


class SaveBusy(ValueError):
    def __init__(self):
        super().__init__("save_busy")


@contextmanager
def saving(db, label):
    try:
        with db.busy_limit(400), db.transaction(label) as transaction:
            yield transaction
    except sqlite3.OperationalError as exc:
        code = getattr(exc, "sqlite_errorcode", 0) & 255
        if code not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise
        raise SaveBusy() from exc


def json_write(fn):
    @wraps(fn)
    def call(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except SaveBusy:
            return json.dumps({"error": "save_busy"})

    return call
