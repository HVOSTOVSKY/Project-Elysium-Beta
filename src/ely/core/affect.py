"""Track mood as a continuous state across turns."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from ely.core.personal import affirmative_match, personal_text

VALENCE_HALF_LIFE = 2.5
AROUSAL_HALF_LIFE = 1.0

NIGHT_ENERGY = {0: -0.7, 1: -0.8, 2: -0.85, 3: -0.85, 4: -0.75, 5: -0.55,
                6: -0.3, 23: -0.3}

EMOTIONS = ("happy", "soft", "love", "proud", "surprised", "curious",
            "confused", "think", "annoyed", "argue", "smirk", "sleepy",
            "neutral")

@dataclass
class Mood:
    valence: float = 0.0
    arousal: float = 0.0
    energy: float = 0.0
    updated: float = 0.0
    note: str = ""

    def clamp(self) -> Mood:
        return replace(self,
                       valence=max(-1.0, min(1.0, self.valence)),
                       arousal=max(-1.0, min(1.0, self.arousal)),
                       energy=max(-1.0, min(1.0, self.energy)))

def decay(mood: Mood, now: float) -> Mood:

    if mood.updated <= 0:
        return replace(mood, updated=now)
    if now <= mood.updated:
        return mood
    hours = (now - mood.updated) / 3600.0
    v_half, a_half = VALENCE_HALF_LIFE, AROUSAL_HALF_LIFE

    if mood.valence < 0:
        v_half *= 2.0
    fade_v = 0.5 ** (hours / v_half)
    fade_a = 0.5 ** (hours / a_half)

    rested = 0.35 * min(1.0, hours / 3.0)
    return replace(mood,
                   valence=mood.valence * fade_v,
                   arousal=mood.arousal * fade_a,
                   energy=min(1.0, mood.energy + rested),
                   updated=now)

def apply(mood: Mood, shift: dict, *, note: str = "",
          now: float = 0.0) -> Mood:

    out = replace(mood,
                  valence=mood.valence + float(shift.get("valence", 0.0)),
                  arousal=mood.arousal + float(shift.get("arousal", 0.0)),
                  energy=mood.energy + float(shift.get("energy", 0.0)),
                  note=note or mood.note,
                  updated=now or mood.updated)
    return out.clamp()

def daily_energy(mood: Mood, hour: int) -> float:
    """Adjust energy for time of day, accepting an explicit hour for tests."""
    pressure = NIGHT_ENERGY.get(int(hour), 0.0)
    return max(-1.0, mood.energy + pressure)

def label(mood: Mood, hour: int) -> str:

    energy = daily_energy(mood, hour)
    if energy < -0.6:
        return "sleepy"
    v, a = mood.valence, mood.arousal
    if v > 0.5 and a > 0.35:
        return "happy"
    if v > 0.5:
        return "soft"
    if v < -0.5 and a > 0.3:
        return "annoyed"
    if v < -0.5:
        return "soft"
    if v < -0.3 and a > 0.15:
        return "argue"
    if a > 0.45 and v > 0.1:
        return "curious"
    if a > 0.45:
        return "think"
    if a < -0.4 and v > 0.2:
        return "sleepy" if energy < -0.35 else "soft"
    return "neutral"

_USER_PATTERNS: tuple[tuple[str, re.Pattern, dict], ...] = (
    ("благодарность", re.compile(
        r"\b(?:спасиб(?:о+|ки|очки|ище)?|благодар(?:ю|им|ен|на|ны|ность)|"
        r"молодец|умница|круто|классно|здорово|ты лучшая|обожаю|люблю тебя)\b|❤|🥰|😄|👍|👏", re.I),
     {"valence": 0.4, "arousal": 0.15}),
    ("извинение", re.compile(
        r"\b(?:прости(?:те)?|извини(?:те)?|извиняюсь|извиняемся|виноват[аы]?|я был не прав)\b", re.I),
     {"valence": 0.25, "arousal": -0.05}),
    ("приветствие", re.compile(
        r"(?:^|\n)\s*(?:привет|приветик|доброе утро|добрый день|"
        r"добрый вечер|здравствуй|хай|здорово)\b", re.I),
     {"valence": 0.15, "arousal": 0.05}),
    ("грубость", re.compile(
        r"\b(?:заткнись|отвали|дура|тупая|бесишь|идиотка|надоела|достала|"
        r"ненавижу тебя)\b|🖕|🤬", re.I),
     {"valence": -0.5, "arousal": 0.35}),
    ("спор", re.compile(
        r"\b(?:ты не права?|ты неправ[аы]?|ошибаешься|неправильно|"
        r"чушь|ерунда|бред(?=[;.!?])|я против)\b", re.I),
     {"valence": -0.15, "arousal": 0.25}),
    ("срочность", re.compile(r"\b(?:срочно|немедленно|быстрее|как можно скорее)\b|!!+", re.I),
     {"arousal": 0.3}),
    ("усталость собеседника", re.compile(
        r"\b(?:я устала?|не могу больше|мне тяжело|я вымотал(?:ся|ась)|плохой день|"
        r"мне грустно|не знаю, что делать)\b", re.I),
     {"valence": -0.12, "arousal": -0.1}),
)

_REPLY_PATTERNS: tuple[tuple[str, re.Pattern, dict], ...] = (
    ("радость в ответе", re.compile(
        r"\b(?:рада|отлично|получилось|ура|люблю тебя|здорово)\b|😄|😊", re.I),
     {"valence": 0.2}),
    ("раздражение в ответе", re.compile(
        r"опять\b|сколько можно|ну вот\b|серьёзно\?", re.I),
     {"valence": -0.1, "arousal": 0.1}),
)

SELF_WEIGHT = 0.4

def from_user_text(text: str) -> tuple[dict, str]:
    """Return (delta, name) pairs inferred from the user's message."""
    low = str(text or "")
    shift: dict[str, float] = {}
    why = ""
    for name, rx, delta in _USER_PATTERNS:
        if affirmative_match(rx, low):
            # Urgency changes arousal without resetting the tone of the message.
            for key, amount in delta.items():
                shift[key] = shift.get(key, 0.0) + amount
            why = why or name
    if len(low) > 1500:
        shift["energy"] = shift.get("energy", 0.0) - 0.05
    return shift, why

def from_reply_text(text: str) -> tuple[dict, str]:
    """Apply smaller impulses from Eliza's own answer."""
    low = personal_text(str(text or ""))
    shift: dict[str, float] = {}
    why = ""
    for name, rx, delta in _REPLY_PATTERNS:
        if affirmative_match(rx, low):
            shift = {k: shift.get(k, 0.0) + v * SELF_WEIGHT
                     for k, v in delta.items()}
            why = why or name
    return shift, why

_FEELINGS = {
    "happy": "тебе сейчас хорошо, день складывается",
    "soft": "на душе у тебя спокойно и тепло",
    "love": "тебя сейчас переполняет нежность",
    "proud": "ты собой сейчас довольна",
    "surprised": "ты удивлена происходящим",
    "curious": "тебе любопытно, руки чешутся разобраться",
    "confused": "ты слегка запуталась в происходящем",
    "think": "ты собранная и напряжённо думаешь",
    "annoyed": "тебя раздражает происходящее",
    "argue": "ты внутренне споришь с собеседником",
    "smirk": "тебе сейчас иронично",
    "sleepy": "тебя клонит в сон",
    "neutral": "настроение ровное, без особого цвета",
}

_TIRED = ((-1.01, "ты вымоталась за день"),
          (-0.5, "ты ощутимо устала"),
          (-0.2, "ты немного устала"))

def describe(mood: Mood, hour: int, now: float = 0.0) -> str:

    feeling = label(mood, hour)
    feel = ("тебе тихо грустно" if mood.valence < -0.5 and feeling == "soft"
            else _FEELINGS.get(feeling, _FEELINGS["neutral"]))
    energy = daily_energy(mood, hour)
    tired = ""
    for threshold, wording in _TIRED:
        if energy <= threshold:
            tired = wording
            break
    text = f"Сейчас {feel}"
    if tired:
        if feeling == "sleepy":
            text += f" — {tired}"
        else:
            text += f", но {tired}"
    text += "."

    if mood.updated > 0 and mood.note and now > mood.updated:
        hours = (now - mood.updated) / 3600.0
        if hours >= 6:
            text += " С тех пор ничего заметного не происходило."
    return text

def snapshot(mood: Mood, hour: int, now: float) -> dict:

    m = decay(mood, now)
    return {
        "valence": round(m.valence, 3),
        "arousal": round(m.arousal, 3),
        "energy": round(daily_energy(m, hour), 3),
        "emotion": label(m, hour),
        "note": m.note,
        "updated": m.updated,
        "description": describe(m, hour, now),
    }
