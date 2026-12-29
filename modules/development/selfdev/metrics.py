"""Measure an autonomous edit against its own unchanged baseline."""
from __future__ import annotations

import math


def uses_ab_metrics(action: str) -> bool:
    """Apply metrics to self-improvement tasks only."""
    return action == "selfdev"

def _fmt(value: float | int) -> str:
    return f"{value:.2f}" if isinstance(value, float) else str(value)

def compare_metrics(before: dict, current: dict) -> dict:
    regressions = []
    summary = []
    for task, old in before.items():
        new = current.get(task, {})
        for key in ("completed", "quality", "false_done", "noise", "calls"):
            was, became = old.get(key), new.get(key)
            if was is None:
                continue
            if not isinstance(became, (int, float)) or not math.isfinite(became):
                regressions.append(key)
                summary.append(f"{task}.{key} — нет корректного замера")
                continue
            if was != became:
                summary.append(f"{task}.{key}={_fmt(was)}→{_fmt(became)}")
            if (key in ("completed", "quality") and became < was
                    or key in ("false_done", "noise") and became > was
                    or key == "calls" and became > max(2, was * 1.5)):
                regressions.append(key)
    return {"regressions": sorted(set(regressions)), "summary": ", ".join(summary)}
