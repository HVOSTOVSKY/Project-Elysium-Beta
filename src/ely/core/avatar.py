"""Expose short reaction names to clients without disclosing paths, code or chat text."""

import math

LAYERS = {
    "pose": ("neutral", "lean", "listen", "relax", "proud"),
    "expression": (
        "neutral",
        "delight",
        "thoughtful",
        "excited",
        "shy",
        "tired",
        "focus",
        "inspired",
        "smirk",
        "angry",
        "sorrow",
        "surprised",
    ),
    "gesture": (
        "wave",
        "nod",
        "bow",
        "think",
        "tilt",
        "stretch",
        "sway",
        "cheek",
        "yawn",
        "talk",
        "read",
        "phone",
        "sip",
        "peek",
    ),
    "gaze": ("cursor", "user", "studio", "point"),
    "aura": ("gold", "rose", "lilac", "ice", "off"),
    "scene": ("idle", "paint", "compose", "listen", "edit", "write", "idea", "reflect"),
}

def number(value: object, low: float, high: float) -> float:
    if (
        not isinstance(value, (int, float))
        or isinstance(value, bool)
        or not low <= value <= high
        or not math.isfinite(value)
    ):
        raise ValueError(f"Нужно конечное число от {low} до {high}")
    return float(value)

def reaction(layer, name, duration=5.0, strength=1.0, x=0.0, y=0.0):
    if not isinstance(layer, str) or name not in LAYERS.get(layer, ()):
        raise ValueError("Неизвестная реакция аватара")
    return {
        "layer": layer,
        "name": name,
        "duration": number(duration, 0.5, 60),
        "strength": number(strength, 0, 1),
        "x": number(x, -1, 1),
        "y": number(y, -1, 1),
    }
