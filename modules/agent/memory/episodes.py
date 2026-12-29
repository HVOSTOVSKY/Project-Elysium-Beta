"""Apply explicit corrections from the conversation to episodic memory."""
from __future__ import annotations

import re

CORRECTION = re.compile(
    r"(?<![а-яё])(?:не\s+(?:кидай|пиши|говори|делай|используй|отправляй|"
    r"исправляй|меняй|надо|нужно)|лучше\s+не|предпочитаю|"
    r"мне\s+(?:больше\s+)?нравится|хочу,?\s+чтобы\s+ты|"
    r"(?:говори|пиши)\s+по-русски)", re.I)

def explicit_rule(talk: list[dict]) -> tuple[str, float]:
    """Find the user's most recent direct correction, ignoring internal annotations."""
    for message in reversed(talk[-20:]):
        if message.get("role") != "user":
            continue
        text = " ".join(str(message.get("content") or "").split()).strip()
        if not text or text.startswith("[") or len(text) > 500:
            continue
        if CORRECTION.search(text):
            return text, 1.0
    return "", 0.0
