"""Score autonomous actions after mandatory checks."""
from __future__ import annotations


def score_action(action: str, *, interest: float, unresolved: float,
                 emotional: float, urgency: float, resource_cost: float,
                 annoyance: float) -> float:
    """Balance interest, need, emotion and urgency against resource cost and risk."""
    del action
    return (interest + 1.4 * unresolved + 0.6 * emotional + urgency
            - 1.2 * resource_cost - 1.5 * annoyance)

def choose_action(candidates: dict[str, float]) -> tuple[str, float]:
    """Choose the best action or rest when all available scores are negative."""
    if not candidates:
        return "", 0.0
    action, score = max(candidates.items(), key=lambda item: item[1])
    return ("", score) if score < 0 else (action, score)
