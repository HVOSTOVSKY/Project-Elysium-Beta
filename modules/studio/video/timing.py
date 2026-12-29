"""Fit H3 generation to 5+17k frames while keeping edit lengths frame-accurate."""

import math

FPS = 24
MAX = 15 * FPS

def target(data):
    if "shot_frames" in data:
        n = data["shot_frames"]
        if type(n) is not int or not 30 <= n <= MAX:
            raise ValueError("Недопустимая длина сцены")
        return n
    if "seconds" not in data:
        return 90 if data.get("long") else 56
    seconds = str(data["seconds"]).strip().lower()
    if seconds in ("", "auto", "авто"):
        seconds = 6 if data.get("hd") else 10
    try:
        value = float(str(seconds).replace(",", "."))
    except ValueError as exc:
        raise ValueError("Введите от 2 до 15 секунд или Авто") from exc
    if not 2 <= value <= 15:
        raise ValueError("Длительность сцены от 2 до 15 секунд")
    return round(value * FPS)

def native(frames):
    return 5 + 17 * math.ceil((max(frames, 56) - 5) / 17)

def limit(data):
    if "shot_seconds" not in data:
        return None
    value = str(data["shot_seconds"]).strip().lower()
    if value in ("", "авто", "auto", "0"):
        if data.get("music"):
            return (6 if data.get("hd") else 8) * FPS
        return (6 if data.get("hd") else 10 if data.get("large") else 15) * FPS
    result = target({"seconds": value})
    if result < 4 * FPS:
        raise ValueError("Длина плана для фильма от 4 до 15 секунд")
    return result
