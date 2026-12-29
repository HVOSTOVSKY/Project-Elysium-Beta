"""Verify the provenance of personality traits."""
from __future__ import annotations

AUTOMATED_ORIGINS = ("selfdev", "benchmark", "eval", "a/b", "autonomy")


def trait_origin_allowed(origin: str) -> bool:
    low = (origin or "").strip().lower()
    return not any(mark in low for mark in AUTOMATED_ORIGINS)


def trait_evidence_allowed(evidence: dict) -> bool:
    source = str(evidence.get("source") or "").lower()
    if source in AUTOMATED_ORIGINS:
        return False
    return bool(str(evidence.get("event") or "").strip()
                and str(evidence.get("reflection") or "").strip())
