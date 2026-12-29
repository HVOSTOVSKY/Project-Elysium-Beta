"""Check that intentions and speech style survive persistence."""
from __future__ import annotations

import re

GENERIC_ASSISTANT = re.compile(
    r"я\s+(?:ассистент|помощник|ии\b|искусственный\s+интеллект)|"
    r"чем\s+могу\s+помочь|как\s+могу\s+помочь|я\s+являюсь\s+языковой\s+моделью",
    re.I)


def personality_issues(text: str) -> list[str]:
    return ["уход в безликого ассистента"] if GENERIC_ASSISTANT.search(text or "") else []


def intentions_preserved(before: list[str], after: list[str]) -> bool:
    return all(intention in after for intention in before)
