"""Rolls and three independent death saves."""

from __future__ import annotations

import random
import re
from dataclasses import dataclass, field

DICE_RE = re.compile("^\\s*(\\d*)\\s*[dдк]\\s*(\\d+)\\s*([+-]\\s*\\d+)?\\s*$", re.I)


def threshold(faces: int) -> int:
    return faces // 2 + 1


@dataclass
class Roll:
    dice: list[int] = field(default_factory=list)
    modifier: int = 0
    total: int = 0
    target: int = 0
    success: bool = False
    critical: bool = False
    is_fail: bool = False
    record: str = ""


def roll(record: str, dc: int = 0, die=random.randint) -> Roll:
    match = DICE_RE.match(record or "")
    if not match:
        raise ValueError("invalid dice")
    amount = int(match.group(1) or 1)
    faces = int(match.group(2))
    modifier = int((match.group(3) or "0").replace(" ", ""))
    if not 1 <= amount <= 20 or not 2 <= faces <= 100:
        raise ValueError("invalid dice")
    dice = [die(1, faces) for _ in range(amount)]
    total = sum(dice) + modifier
    target = dc or threshold(faces) * amount
    crit = amount == 1 and dice[0] == faces
    fail = amount == 1 and dice[0] == 1
    return Roll(
        dice=dice,
        modifier=modifier,
        total=total,
        target=target,
        success=total >= target and (not fail),
        critical=crit,
        is_fail=fail,
        record=record,
    )


SAVE_DC = "d20"
SAVES_NEEDED = 2
SAVE_ATTEMPTS = 3
HP_AFTER_REVIVE = 1


@dataclass
class DeathSave:
    dice: list[Roll] = field(default_factory=list)
    successes: int = 0
    stood: bool = False
    died: bool = False
    female: bool = False


def death_save(die=random.randint, *, female: bool = False) -> DeathSave:
    outcome = DeathSave(female=female)
    for _ in range(SAVE_ATTEMPTS):
        rolled = roll(SAVE_DC, die=die)
        outcome.dice.append(rolled)
        outcome.successes += 1 if rolled.success else 0
    outcome.stood = outcome.successes >= SAVES_NEEDED
    outcome.died = not outcome.stood
    return outcome
