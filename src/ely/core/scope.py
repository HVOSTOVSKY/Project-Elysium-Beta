"""Track the current speaker's memory scope and role."""

from __future__ import annotations

import contextvars

_scope: contextvars.ContextVar[str] = contextvars.ContextVar(
    "ely_scope", default="default")
_role: contextvars.ContextVar[str] = contextvars.ContextVar(
    "ely_role", default="admin")
_session: contextvars.ContextVar[str] = contextvars.ContextVar(
    "ely_session", default="")


def set_session(session: str) -> contextvars.Token:
    return _session.set(session)


def reset_session(token: contextvars.Token) -> None:
    _session.reset(token)


def current_session() -> str:
    return _session.get()


def set_scope(scope: str) -> contextvars.Token:
    return _scope.set(scope or "default")


def reset_scope(token: contextvars.Token) -> None:
    try:
        _scope.reset(token)
    except ValueError:
        pass


def current_scope() -> str:
    return _scope.get()


def set_role(role: str) -> contextvars.Token:
    return _role.set(role if role in {"admin", "moderator", "guest"} else "guest")


def reset_role(token: contextvars.Token) -> None:
    try:
        _role.reset(token)
    except ValueError:
        pass


def current_role() -> str:
    return _role.get()


def active_table(registry, scope: str) -> bool:
    """Consult an optional game master for older events without a game ID."""
    record = getattr(registry, "plugins", {}).get("gm")
    checker = getattr(getattr(record, "instance", None), "_at_table", None)
    return callable(checker) and bool(checker(scope))
