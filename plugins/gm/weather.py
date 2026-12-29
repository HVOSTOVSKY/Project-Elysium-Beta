"""Describe seasons, weather, omens and holidays in the campaign calendar."""

from __future__ import annotations

import random
import zlib

FANTASY, OLDEN = "фэнтези", "старина"

YEAR = 365

SEASONS = (
    ("зима", 335, 59),
    ("весна", 60, 151),
    ("лето", 152, 243),
    ("осень", 244, 334),
)

SEASON_START = {"зима": 335, "весна": 60, "лето": 152, "осень": 244}

WEATHER: dict[str, tuple[tuple[str, int], ...]] = {
    "зима": (
        ("ясно и морозно", 3),
        ("пасмурно, сыплет снег", 4),
        ("метель", 1),
        ("оттепель, под ногами слякоть", 1),
        ("серо и холодно", 3),
    ),
    "весна": (
        ("солнечно, но прохладно", 3),
        ("моросит дождь", 3),
        ("ветрено", 2),
        ("тепло, всё в цвету", 2),
        ("туман с утра", 1),
    ),
    "лето": (
        ("жарко и солнечно", 4),
        ("душно, к вечеру гроза", 2),
        ("тёплый ливень", 1),
        ("ясно, лёгкий ветер", 3),
    ),
    "осень": (
        ("пасмурно и сыро", 3),
        ("холодный дождь", 3),
        ("туман", 2),
        ("ясно и зябко, листопад", 2),
        ("ветер рвёт листву", 1),
    ),
}

ICONS = {
    "снег": "🌨",
    "метел": "🌨",
    "мороз": "❄️",
    "гроз": "⛈",
    "ливень": "🌧",
    "дожд": "🌧",
    "морос": "🌦",
    "туман": "🌫",
    "ветр": "💨",
    "ветер": "💨",
    "жарк": "☀️",
    "солнеч": "☀️",
    "ясно": "🌤",
    "пасмур": "☁️",
    "серо": "☁️",
    "слякот": "🌧",
}

HOLIDAYS_OLD = (
    (80, "Праздник цветов", "весеннее равноденствие: венки, танцы, первые ярмарки"),
    (
        172,
        "Ночь костров",
        "летнее солнцестояние: костры до утра, гадания, прыжки через огонь",
    ),
    (
        265,
        "Праздник урожая",
        "столы на площади, сидр, песни, сборщики податей тут как тут",
    ),
    (304, "Ночь духов", "двери запирают, у порогов ставят свечи и хлеб для мёртвых"),
    (330, "Первый снег", "дети катаются с горок, в тавернах варят горячее вино"),
    (355, "Долгая ночь", "зимнее солнцестояние: огни до рассвета, дары близким"),
)

HOLIDAYS_NEW = (
    (1, "Новый год", "ёлки, салюты, все дома или в гостях"),
    (45, "День влюблённых", "цветы, свидания, полные кафе"),
    (67, "8 марта", "цветы, поздравления, выходной"),
    (244, "1 сентября", "школьники с букетами, пробки"),
    (304, "Хэллоуин", "костюмы, вечеринки, тыквы в витринах"),
    (365, "Канун Нового года", "суета, подарки, очереди"),
)


def _seed(party, *extra) -> int:
    return zlib.crc32(":".join(str(x) for x in (party.key, *extra)).encode())


def season_of(doy: int) -> str:
    for name, first, last in SEASONS:
        if first <= last and first <= doy <= last:
            return name
        if first > last and (doy >= first or doy <= last):
            return name
    return "лето"


def weather_of(party, day: int) -> str:
    season = season_for_day(party, day)
    rnd = random.Random(_seed(party, "погода", day))
    options = WEATHER[season]
    return rnd.choices([w for w, _ in options], weights=[n for _, n in options])[0]


def season_for_day(party, day: int) -> str:
    manual = party.world().get("сезон_вручную") if hasattr(party, "world") else None
    if isinstance(manual, str) and manual in WEATHER:
        return manual
    return season_of(party.calendar().day_of_year(day))


def raining(party):
    current = weather_of(party, party.day)
    return "дожд" in current or "ливень" in current


def icon(weather: str) -> str:
    low = (weather or "").lower()
    return next((mark for word, mark in ICONS.items() if word in low), "")


def holidays(era: str):
    return HOLIDAYS_OLD if era in (FANTASY, OLDEN) else HOLIDAYS_NEW


def holiday_near(party, day: int, *, calendar=None) -> tuple[int, str, str] | None:
    era = party.era()
    for ahead in range(0, 3):
        doy = (
            calendar.day_of_year(day + ahead)
            if calendar is not None
            else party.calendar().day_of_year(day + ahead)
        )
        for when, name, about in holidays(era):
            if when == doy:
                return (ahead, name, about)
    return None
