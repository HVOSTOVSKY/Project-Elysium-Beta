"""Manage campaign dates, leap years and in-game dates."""

from __future__ import annotations

import datetime as dt
import logging
import re
from dataclasses import dataclass

from ely.core import quiet

_log = logging.getLogger("ely.gm.dates")

KEY = "календарь"


def set_in(world: dict, cal: dict) -> dict:
    world = world if isinstance(world, dict) else {}
    world[KEY] = dict(cal)
    return world


GREG, OWN = ("григ", "свой")

LENGTHS = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)

MONTHS = (
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
)

OWN_MONTHS = (
    "студня",
    "лютня",
    "березня",
    "цветня",
    "травня",
    "червня",
    "липня",
    "серпня",
    "вересня",
    "листопада",
    "грудня",
    "снежня",
)


@dataclass(frozen=True)
class Calendar:
    start: int
    year: int
    kind: str = GREG
    era: str = ""

    def _offset(self, day: int) -> int:
        return self.start - 1 + max(1, day) - 1

    def date(self, day: int) -> tuple[int, int, int]:
        n = self._offset(day)
        if self.kind == GREG and 1 <= self.year <= 9999:
            try:
                when = dt.date(self.year, 1, 1) + dt.timedelta(n)
            except OverflowError as fault:
                quiet.warn(_log, "dates.Calendar.date: %s", fault)
            else:
                return (when.day, when.month, when.year)
        year, doy = (self.year + n // 365, n % 365)
        for month, length in enumerate(LENGTHS, 1):
            if doy < length:
                return (doy + 1, month, year)
            doy -= length
        return (31, 12, year)

    def day_of_year(self, day: int) -> int:
        d, m, _y = self.date(day)
        return sum(LENGTHS[: m - 1]) + min(d, LENGTHS[m - 1])

    def text(self, day: int) -> str:
        d, m, y = self.date(day)
        if self.kind == GREG:
            return f"{d:02d}.{m:02d}.{y}"
        return f"{d} {OWN_MONTHS[m - 1]} {y}" + (f" {self.era}" if self.era else "")

    def long(self, day: int) -> str:
        d, m, y = self.date(day)
        names = MONTHS if self.kind == GREG else OWN_MONTHS
        return f"{d} {names[m - 1]} {y}" + (
            f" {self.era}" if self.era and self.kind != GREG else ""
        )

    def day_of(self, d: int, m: int, y: int | None) -> int | None:
        if not (1 <= m <= 12 and 1 <= d <= 31):
            return None
        if self.kind == GREG:
            try:
                first = dt.date(self.year, 1, 1) + dt.timedelta(self.start - 1)
            except (ValueError, OverflowError):
                return None
            years = (
                (y,) if y is not None else range(first.year, min(first.year + 9, 10000))
            )
            for year in years:
                try:
                    when = dt.date(year, m, d)
                except ValueError:
                    continue
                if y is not None or when >= first:
                    return (when - first).days + 1
            return None
        if d > LENGTHS[m - 1]:
            return None
        doy = sum(LENGTHS[: m - 1]) + d - 1
        year = y if y is not None else self.year
        n = (year - self.year) * 365 + doy - (self.start - 1)
        if y is None and n < 0:
            n += 365
        return n + 1

    def find(self, text: str) -> tuple[int, int, int] | None:
        low = text.lower().replace("ё", "е")
        hit = re.search("(?<![\\d:.])(\\d{1,2})\\.(\\d{1,2})\\.(\\d{2,4})(?!\\d)", low)
        if hit:
            y = int(hit.group(3))
            if y < 100:
                y += self.year // 100 * 100
            day = self.day_of(int(hit.group(1)), int(hit.group(2)), y)
            if day is not None:
                return (day, hit.start(), hit.end())
        names = MONTHS if self.kind == GREG else OWN_MONTHS
        stems = "|".join(n[:3] for n in names)
        hit = re.search(
            f"(?<!\\d)(\\d{{1,2}})\\s+({stems})[а-я]*(?:\\s+(\\d{{3,4}})(?!\\s*час))?",
            low,
        )
        if hit:
            m = next((i for i, n in enumerate(names, 1) if n[:3] == hit.group(2)))
            day = self.day_of(
                int(hit.group(1)), m, int(hit.group(3)) if hit.group(3) else None
            )
            if day is not None:
                return (day, hit.start(), hit.end())
        return None
