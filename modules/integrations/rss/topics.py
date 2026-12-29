"""Define topics and filters for news feeds."""

from __future__ import annotations

import re

TOPICS: dict[str, list[str]] = {
    "искусственный интеллект": [
        "ai", "artificial intelligence", "llm", "neural", "machine learning",
        "deep learning", "language model", "computer vision",
        "transformer", "diffusion", "ии", "нейросет", "нейронн",
    ],
    "игры": [
        "game", "games", "gaming", "gamedev", "steam", "unreal", "unity",
        "godot", "console", "playstation", "xbox", "nintendo", "indie",
        "игр", "геймдев",
    ],
    "астрономия": [
        "astronomy", "astronomer", "telescope", "nasa", "esa",
        "spacecraft", "orbit", "galaxy", "exoplanet", "asteroid",
        "comet", "eclipse", "meteor", "cosmic", "astrophys",
        "астроном", "космос", "телескоп", "орбит",
    ],
    "робототехника": [
        "robot", "robotics", "drone", "humanoid", "boston dynamics",
        "actuator", "робот", "дрон",
    ],
    "программирование": [
        "programming", "compiler", "rust", "python", "kernel", "linux",
        "open source", "release", "программир", "разработ",
    ],
    "музыка": [
        "music", "audio", "synth", "daw", "ableton", "музык", "звук",
    ],
}

WORD_RE: dict[str, re.Pattern[str]] = {}


def _pattern(word: str) -> re.Pattern[str]:
    if word not in WORD_RE:
        latin = all(ord(sign) < 128 for sign in word)
        tail = r"(?![\w])" if latin and len(word) <= 3 else r""
        WORD_RE[word] = re.compile(rf"(?<![\w]){re.escape(word)}{tail}",
                                 re.IGNORECASE)
    return WORD_RE[word]


def words_for(topics: str) -> list[str]:
    found: list[str] = []
    for raw in re.split(r"[,;]", topics or ""):
        topic = raw.strip().lower()
        if not topic:
            continue
        known = TOPICS.get(topic)
        if known is None:
            for key, words in TOPICS.items():
                if key in topic or topic in key:
                    known = words
                    break
        found += known if known else [topic]
    seen: list[str] = []
    for word in found:
        if word not in seen:
            seen.append(word)
    return seen


def matches(text: str, words: list[str]) -> bool:
    return any(_pattern(word).search(text) for word in words)
