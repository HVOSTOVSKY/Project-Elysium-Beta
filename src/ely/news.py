"""Present concise release notes for users."""

from __future__ import annotations

from . import __version__
from .i18n import pack

EVERYONE, OWNER = "all", "owner"


def _release(locale):
    messages = pack(locale)["release"]
    return (
        (
            __version__,
            "2026-12-26",
            ((EVERYONE, messages["changes"]), (OWNER, messages["maintenance"])),
        ),
    )


NEWS = _release("ru")


def latest() -> str:
    return NEWS[0][0] if NEWS else ""


def for_reader(
    owner: bool, limit: int = 2, *, locale: str = "ru"
) -> list[tuple[str, str, list[str]]]:

    out: list[tuple[str, str, list[str]]] = []
    for version, date, entries in _release(locale):
        lines = [text for whom, text in entries if owner or whom == EVERYONE]
        if lines:
            out.append((version, date, lines))
        if len(out) >= limit:
            break
    return out
