"""Provide consistent timestamps for memory and conversation resumption."""
from __future__ import annotations

from datetime import datetime


def _plural(number: int, one: str, few: str, many: str) -> str:
    tail = number % 100
    if 11 <= tail <= 14:
        return many
    if tail % 10 == 1:
        return one
    if 2 <= tail % 10 <= 4:
        return few
    return many


def date_label(stamp: float, now: float | None = None) -> str:

    if not stamp:
        return "дата неизвестна"
    moment = datetime.fromtimestamp(stamp).astimezone()
    current = datetime.now().astimezone() if now is None \
        else datetime.fromtimestamp(now).astimezone()
    days = (current.date() - moment.date()).days
    if days == 0:
        return f"сегодня {moment:%H:%M}"
    if days == 1:
        return f"вчера {moment:%H:%M}"
    if 1 < days < 7:
        return f"{days} {_plural(days, 'день', 'дня', 'дней')} назад, {moment:%d.%m.%y}"
    return f"{moment:%d.%m.%y}"


def duration_label(seconds: float) -> str:
    seconds = max(0, int(seconds))
    if seconds >= 86400:
        days = round(seconds / 86400)
        return f"{days} {_plural(days, 'день', 'дня', 'дней')}"
    if seconds >= 3600:
        hours = round(seconds / 3600)
        return f"{hours} {_plural(hours, 'час', 'часа', 'часов')}"
    minutes = max(1, round(seconds / 60))
    return f"{minutes} {_plural(minutes, 'минута', 'минуты', 'минут')}"


def gap_note(previous: float, now: float) -> str:

    if not previous or now - previous < 900:
        return ""
    return ("[Временной разрыв: последняя реплика была "
            f"{date_label(previous, now)} ({duration_label(now - previous)} назад). "
            "Не продолжай автоматически прежнее намерение, график или состояние: "
            "сначала ответь на новую реплику, а старые планы и факты проверь "
            "по дате и исходу.]")
