"""Provide consistent timestamps for memory and conversation resumption."""
from __future__ import annotations

import math
import re
from datetime import datetime, timedelta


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
    return f"{moment:%d.%m.%y %H:%M}"


def duration_label(seconds: float) -> str:
    days, rest = divmod(max(0, int(seconds)), 86400)
    hours, rest = divmod(rest, 3600)
    units = ((days, "день", "дня", "дней"), (hours, "час", "часа", "часов"),
             (rest // 60, "минута", "минуты", "минут"))
    return " ".join(f"{n} {_plural(n, one, few, many)}"
                    for n, one, few, many in units if n) or "меньше минуты"


PAUSE = 900
_WEEK = ("понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье")
_CONTACT = re.compile(
    r"\b(?:общались|переписывались|разговаривали|говорили|(?:тебе|не) писал[аи]?|"
    r"писал[аи]? тебе|на связи|молчал[аи]?|отсутствовал[аи]?|пропадал[аи]?|меня не было|"
    r"последн\w+ (?:сообщени[яйе]|разговор[а]?|переписк[аи]|реплик[аи])|"
    r"нашего разговора|нашей переписки)\b", re.I)


def calendar_note(now: float) -> str:
    today = datetime.fromtimestamp(now).date()
    labels = []
    for i, label in enumerate(("сегодня", "завтра", "послезавтра")):
        day = today + timedelta(days=i)
        labels.append(f"{label} — {_WEEK[day.weekday()]} {day:%d.%m.%Y}")
    return "Календарь: " + ", ".join(labels) + ". Не добавляй к дню недели дату без просьбы."


def asks_about_contact(text: str) -> bool:
    return bool(_CONTACT.search(text) and re.search(
        r"\b(?:сколько|давно|когда|последний раз|прошло)\b", text, re.I))


_INTERVAL = re.compile(
    r"(?:(?:привет|здравствуй|элиза?|(?:я )?(?:вернулась|вернулись|вернулся|снова тут|снова здесь))\s+)*"
    r"(?:как давно|давно|сколько(?: времени| дней| часов)?) "
    r"(?:мы (?:с тобой )?не (?:общались|говорили|разговаривали|переписывались)|"
    r"я (?:тебе )?не писала?(?: тебе)?|меня не было|я молчала?|"
    r"прошло с (?:нашего )?последнего (?:разговора|сообщения))", re.I)


def interval_only(text: str) -> bool:
    """Identify a standalone question about elapsed time."""
    return len(text) <= 180 and bool(_INTERVAL.fullmatch(" ".join(re.findall(r"\w+", text))))


def valid_time(value, now: float) -> float:
    try:
        stamp = float(value)
    except (ValueError, TypeError, OverflowError):
        return 0.0
    return stamp if math.isfinite(stamp) and 0 < stamp <= now else 0.0


def gap_note(previous: float, now: float) -> str:

    if not valid_time(previous, now) or now - previous < PAUSE:
        return ""
    moment = datetime.fromtimestamp(previous)
    return (f"[Временной разрыв. Предыдущее сообщение человека в этом чате — "
            f"{_WEEK[moment.weekday()]}, {moment:%d.%m.%Y %H:%M}. "
            f"Прошло {duration_label(now - previous)}. "
            "Не продолжай автоматически старые планы. Упоминай паузу только к месту.]")


def contact_note(stamps: list[float], now: float, text: str) -> str:
    """Newest first, before appending the incoming message."""
    question = asks_about_contact(text)
    if not stamps or not stamps[0]:
        return "[Время предыдущего сообщения неизвестно. Не угадывай.]" if question else ""
    gap = gap_note(stamps[0], now)
    if gap and question:
        return gap + " [Если спрашивают, сколько прошло, назови только длительность паузы. " \
            "Различай дату сообщения и время событий, о которых писали.]"
    if gap or not question:
        return gap
    result = f"С предыдущего сообщения человека прошло {duration_label(now - stamps[0])}."
    for newer, older in zip(stamps, stamps[1:], strict=False):
        if not older or now - newer > 3600:
            break
        if newer - older >= PAUSE:
            result += (f" Пауза до возвращения в этот разговор — {duration_label(newer - older)} "
                       f"(с {datetime.fromtimestamp(older):%d.%m.%Y %H:%M} "
                       f"до {datetime.fromtimestamp(newer):%d.%m.%Y %H:%M}).")
            break
    return f"[{result}]"
