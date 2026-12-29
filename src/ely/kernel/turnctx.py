"""Propagate turn_id across logs, events, journal entries and traces."""

from __future__ import annotations

import contextvars
import logging
import uuid

_turn_id: contextvars.ContextVar[str] = contextvars.ContextVar(
    "ely_turn_id", default="")


def new_turn_id() -> str:

    return uuid.uuid4().hex[:12]


def set_turn_id(turn_id: str) -> contextvars.Token:
    return _turn_id.set(turn_id or "")


def reset_turn_id(token: contextvars.Token) -> None:
    _turn_id.reset(token)


def get_turn_id() -> str:
    return _turn_id.get() or ""


class TurnIdFilter(logging.Filter):


    def filter(self, record: logging.LogRecord) -> bool:
        tid = get_turn_id()
        record.turn = tid or "-"  # type: ignore[attr-defined]
        return True
