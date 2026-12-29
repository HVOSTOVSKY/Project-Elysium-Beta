"""Deliver short service notifications across channels."""

from __future__ import annotations

import logging
from typing import Any

log = logging.getLogger("ely.notify")


def deliver(app: Any, text: str, *, chat_id: int | None = None,
            kind: str = "info") -> list[str]:

    if not app or not text:
        return []
    sent: list[str] = []
    body = str(text).strip()
    reg = getattr(app, "registry", None)
    if reg is None:
        return []

    tg = (reg.channels or {}).get("telegram")
    if tg is not None:
        try:
            if tg.system_notice(body, chat_id):
                sent.append("telegram")
        except Exception as error:
            log.warning("telegram notify: %s", type(error).__name__)

    web = (reg.channels or {}).get("local_web")
    if web is not None:
        try:
            push = getattr(web, "push_notice", None) or getattr(web, "feed_push", None)
            if callable(push):
                push(body, kind=kind)
                sent.append("local_web")
        except Exception as e:  # noqa: BLE001
            log.warning("local_web notify: %s", e)

    try:
        journal = getattr(app, "journal", None) or getattr(
            getattr(app, "ctx", None), "journal", None)
        if journal is not None and hasattr(journal, "write"):
            journal.write("notify", text=body[:500], level=kind)
            sent.append("journal")
    except Exception as e:  # noqa: BLE001
        log.debug("journal notify: %s", e)

    return sent
