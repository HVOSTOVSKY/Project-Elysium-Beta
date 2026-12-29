"""Bound interactive waits without replaying a turn, a roll or a model call."""

import json
import sqlite3
from contextlib import contextmanager
from functools import wraps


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
