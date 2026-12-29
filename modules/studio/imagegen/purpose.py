"""Describe each model's capabilities."""

from __future__ import annotations

BY_EXPERIENCE: dict[str, tuple[tuple[str, ...], str]] = {
    "animosity": (
        ("semi-realism", "contrast", "artistic", "portrait"),
        "полуреализм, высокая контрастность"),
    "qwenimageedit": (
        ("photorealistic", "realistic", "edit", "portrait"),
        "фотореализм и правка; аниме выходит плохо"),
    "molkeun": (
        ("anime", "digital art", "artistic"),
        "digital-art и аниме; фурри выходят слабо"),
    "miaomiao": (
        ("anime", "digital art", "artistic"),
        "digital-art и аниме"),
    "oneobsession": (
        ("anime", "digital art"),
        "digital-art и аниме; фурри выходят слабо"),
    "furrytoonmix": (
        ("anime", "furry", "anthro", "cartoon", "digital art"),
        "аниме и фурри, мультяшная подача"),
    "redcraft23": (
        ("universal", "photorealistic", "artistic", "portrait", "landscape"),
        "Krea 2, универсальная — подходит для большинства сцен"),
}

REJECTED: dict[str, str] = {
    "anima29bliquidmix": "сплошные артефакты, качества нет",
    "ponydiffusionv6xl": "сплошные артефакты, качества нет",
    "rayartshoot": "ничем не выделяется на фоне redcraft Krea 2",
    "redcraftminimax": "Flux-вариант, не нужен рядом с Krea 2",
}

def by_experience(name: str) -> tuple[set[str], str]:
    """Return the model's tags and notes when available."""
    low = (name or "").lower()
    for key_name, (marks, explanation) in BY_EXPERIENCE.items():
        if key_name in low:
            return set(marks), explanation
    return set(), ""

def rejected(name: str) -> str:
    """Explain why a model should be excluded from suggestions."""
    low = (name or "").lower()
    for key_name, reason in REJECTED.items():
        if key_name in low:
            return reason
    return ""
