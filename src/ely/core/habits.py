"""Identify recurring habits from evidence in episodic memory."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime

from .morph import stems

MIN_EPISODES = 3
MIN_SPAN_DAYS = 7.0
MAX_TOPICS = 8
TOPIC_MIN_LEN = 4

GENERIC = frozenset({
    "элиза", "проект", "вопрос", "разговор", "помощь", "сделать",
    "сделали", "работа", "работать", "сегодня", "спасибо",
    "просто", "нужно", "надо", "почему", "итог", "итоги", "разбор",
})

WEEKDAY_DATIVE = ("понедельникам", "вторникам", "средам", "четвергам",
                  "пятницам", "субботам", "воскресеньям")
WEEKDAYS = ("понедельник", "вторник", "среда", "четверг", "пятница",
            "суббота", "воскресенье")

@dataclass
class Candidate:
    """Represent a recurring topic alongside the observations supporting it."""

    topic: str
    weekday: int
    episode_ids: list[int] = field(default_factory=list)
    titles: list[str] = field(default_factory=list)
    count: int = 0
    first: float = 0.0
    last: float = 0.0
    span_days: float = 0.0
    confidence: float = 0.0

    def weekday_name(self) -> str:
        return WEEKDAYS[self.weekday] if 0 <= self.weekday < 7 else "?"

    def _count_ru(self) -> str:
        """Choose the correct Russian noun form for an episode count."""
        return f"{self.count} {plural_ru(self.count, 'эпизод', 'эпизода', 'эпизодов')}"

    def evidence(self, limit: int = 3) -> str:

        when = ""
        if self.first and self.last:
            a = datetime.fromtimestamp(self.first).strftime("%d.%m")
            b = datetime.fromtimestamp(self.last).strftime("%d.%m")
            when = f", с {a} по {b}"
        titles = "; ".join(f"«{t}»" for t in self.titles[:limit])
        ids = ", ".join(str(i) for i in self.episode_ids[:limit])
        return (f"тема «{self.topic}» по {WEEKDAY_DATIVE[self.weekday] if 0 <= self.weekday < 7 else '?'}: "
                f"{self._count_ru()} за {self.span_days:.0f} дн.{when}. "
                f"Примеры: {titles} (эпизоды {ids})")

def plural_ru(n: int, one: str, few: str, many: str) -> str:

    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many

def confidence(count: int, span_days: float) -> float:

    by_count = min(count / 6.0, 1.0)
    by_span = min(span_days / 30.0, 1.0)
    return round(0.9 * (0.6 * by_count + 0.4 * by_span), 2)

def _topics(title: str) -> set[str]:

    return {s for s in stems(str(title or "").lower(), min_len=TOPIC_MIN_LEN)
            if len(s) >= TOPIC_MIN_LEN and s not in GENERIC}

def candidates(episodes: list[dict], *, now: float = 0.0) -> list[Candidate]:

    groups: dict[tuple[str, int], dict[int, dict]] = {}
    for row in episodes or []:
        title = str(row.get("title") or "")
        created = float(row.get("created") or 0)
        episode_id = int(row.get("id") or 0)
        if created <= 0 or episode_id <= 0:

            continue
        day = datetime.fromtimestamp(created).weekday()
        for topic in _topics(title):
            groups.setdefault((topic, day), {})[episode_id] = row

    raw: list[Candidate] = []
    for (topic, day), matches in groups.items():
        if len(matches) < MIN_EPISODES:
            continue
        times = sorted(float(r.get("created") or 0) for r in matches.values())
        span_days = (times[-1] - times[0]) / 86400.0 if len(times) > 1 else 0.0
        if span_days < MIN_SPAN_DAYS:
            continue

        ordered = sorted(matches.values(),
                         key=lambda r: float(r.get("created") or 0))
        raw.append(Candidate(
            topic=topic, weekday=day,
            episode_ids=[int(r.get("id") or 0) for r in ordered],
            titles=[str(r.get("title") or "без названия") for r in ordered],
            count=len(matches), first=times[0], last=times[-1],
            span_days=span_days,
            confidence=confidence(len(matches), span_days)))

    raw.sort(key=lambda c: (-c.count, -c.span_days, c.topic))
    kept: list[Candidate] = []
    kept_ids: list[set[int]] = []
    for cand in raw:
        ids = set(cand.episode_ids)
        same = any(len(ids & old) / max(1, len(ids | old)) >= 0.8
                   for old in kept_ids)
        if same:
            continue
        kept.append(cand)
        kept_ids.append(ids)
        if len(kept) >= MAX_TOPICS:
            break
    return kept

def next_weekday(after: float, weekday: int) -> float:

    base = datetime.fromtimestamp(after)
    shift = (weekday - base.weekday()) % 7
    day = base.replace(hour=0, minute=0, second=0, microsecond=0)
    return day.timestamp() + shift * 86400.0

def expected_window(after: float, weekday: int, hour: float,
                    tolerance_hours: float = 3.0) -> tuple[float, float]:

    start = next_weekday(after, weekday) + max(0.0, hour) * 3600.0 \
        - tolerance_hours * 3600.0
    if start + 2 * tolerance_hours * 3600.0 <= after:

        start += 7 * 86400.0
    return start, start + 2 * tolerance_hours * 3600.0

def mean_hour(episode_times: list[float]) -> float:

    if not episode_times:
        return 12.0
    xs = [datetime.fromtimestamp(float(t)).hour * 15.0
          for t in episode_times]
    x = sum(math.cos(math.radians(a)) for a in xs)
    y = sum(math.sin(math.radians(a)) for a in xs)
    if abs(x) < 1e-9 and abs(y) < 1e-9:
        return 12.0
    hour = math.degrees(math.atan2(y, x)) / 15.0
    return hour % 24.0
