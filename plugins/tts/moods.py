"""Map localized delivery tags to stable voice controls."""
from __future__ import annotations

import re
from functools import cache
from typing import NamedTuple

from ely.i18n import LANGUAGES, pack


class Mood(NamedTuple):
    title: str
    controls: dict[str, float]
    ogg_tag: str = ""

MOODS: dict[str, Mood] = {
    "спокойно": Mood("Спокойно", {"emotions.serene": 2.5}, "[softly]"),

    "нежно": Mood("Нежно", {"emotions.adoring": 2.0, "emotions.serene": 1.0}, "[softly]"),
    "мило": Mood("Мило", {"emotions.cute": 2.5}, "[playful]"),
    "радостно": Mood("Радостно", {"emotions.happy": 2.5, "mood.arousal": 1.0}, "[excited]"),
    "игриво": Mood("Игриво", {"emotions.happy": 1.5, "expressive.expressive": 3.0}, "[playful]"),
    "грустно": Mood("Грустно", {"emotions.sad": 3.5}, "[sad]"),
    "устало": Mood("Устало", {"mood.arousal": -2.0, "delivery.tempo": -1.0}, "[tired]"),
    "сердито": Mood("Сердито", {"emotions.angry": 2.5}, "[angry]"),
    "испуганно": Mood("Испуганно", {"emotions.scared": 5.0}, "[scared]"),
    "растерянно": Mood("Растерянно", {"emotions.confused": 2.0}, ""),
    "удивлённо": Mood("Удивлённо", {"emotions.surprised": 2.5}, ""),
    "смущённо": Mood("Смущённо", {"emotions.embarrassed": 2.5}, ""),
    "шёпотом": Mood("Шёпотом", {"delivery.whisper": 1.3}, "[whispering]"),
    "громко": Mood("Громко", {"delivery.loud": 1.5, "mood.arousal": 1.0}, "[shouting]"),
}

MOOD_IDS = {
    "calm": "спокойно", "gentle": "нежно", "cute": "мило", "happy": "радостно",
    "playful": "игриво", "sad": "грустно", "tired": "устало", "angry": "сердито",
    "scared": "испуганно", "confused": "растерянно", "surprised": "удивлённо",
    "embarrassed": "смущённо", "whisper": "шёпотом", "loud": "громко",
}


@cache
def _localized_tags() -> dict[str, str]:
    return {label.lower(): MOOD_IDS[name] for lang in LANGUAGES
            for name, label in pack(lang)["speech"]["moods"].items() if name in MOOD_IDS}


ALIASES: dict[str, str] = {
    "落ち着いて": "спокойно", "softly": "нежно", "gently": "нежно", "excited": "радостно",
    "whispering": "шёпотом", "shouting": "громко",
    "шепотом": "шёпотом", "шёпот": "шёпотом", "шепот": "шёпотом", "тихо": "шёпотом",
    "спокойная": "спокойно", "спокойствие": "спокойно", "ровно": "спокойно",
    "ласково": "нежно", "мягко": "нежно", "нежная": "нежно",
    "весело": "радостно", "радость": "радостно", "радостная": "радостно", "счастливо": "радостно",
    "игривая": "игриво", "дразня": "игриво", "кокетливо": "игриво",
    "грусть": "грустно", "грустная": "грустно", "печально": "грустно", "с грустью": "грустно",
    "устала": "устало", "сонно": "устало", "усталая": "устало",
    "зло": "сердито", "сердитая": "сердито", "злая": "сердито", "раздражённо": "сердито",
    "раздраженно": "сердито",
    "страшно": "испуганно", "испуганная": "испуганно", "со страхом": "испуганно",
    "растерянная": "растерянно", "удивленно": "удивлённо", "удивление": "удивлённо",
    "смущенно": "смущённо", "смущённая": "смущённо", "смущенная": "смущённо", "стесняясь": "смущённо",
    "мило": "мило", "милая": "мило", "кавайно": "мило",
    "громкая": "громко", "крича": "громко", "крик": "громко",
}

_TAG = re.compile(r"[\[【［]\s*([^\W\d_][\w ]{1,20}?)\s*[\]】］](?!\()")

def mood_key(word: str) -> str:
    """Resolve a known tag or return an empty key for ordinary bracketed text."""
    word = re.sub(r"\s+", " ", word.strip().lower())
    if word in MOODS:
        return word
    return ALIASES.get(word) or MOOD_IDS.get(word) or _localized_tags().get(word, "")

def split_moods(text: str, default: str = "") -> list[tuple[str, str]]:

    out: list[tuple[str, str]] = []
    mood = mood_key(default) if default else ""
    pos = 0
    for found in _TAG.finditer(text or ""):
        key = mood_key(found.group(1))
        if not key:
            continue
        piece = text[pos:found.start()].strip()
        if piece:
            out.append((mood, piece))
        mood, pos = key, found.end()
    tail = (text or "")[pos:].strip()
    if tail:
        out.append((mood, tail))
    return out

def strip_moods(text: str) -> str:
    """Remove inline delivery tags for engines without mood controls."""
    return " ".join(piece for _mood, piece in split_moods(text))

def controls_for(mood: str, snap: dict | None, sentence: str) -> dict[str, float]:

    del sentence
    if mood in MOODS:
        return dict(MOODS[mood].controls)
    if not snap:
        return {}
    valence = float(snap.get("valence") or 0.0)
    arousal = float(snap.get("arousal") or 0.0)
    energy = float(snap.get("energy") or 0.0)
    out: dict[str, float] = {}
    if abs(valence) >= 0.45:
        out["mood.valence"] = round(1.5 * (1 if valence > 0 else -1), 2)
    if arousal >= 0.45:
        out["mood.arousal"] = 1.0
    elif arousal <= -0.45 or energy <= -0.6:
        out["mood.arousal"] = -1.2
    return out
