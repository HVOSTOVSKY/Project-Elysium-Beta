"""Track observed outcomes independently of self-assessment and exit status."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Outcome:
    id: str
    scope: str
    session: str
    turn_id: str
    intention_id: int | None
    kind: str
    status: str
    evidence: list[dict]
    summary: str
    next_step: str
    created: float
