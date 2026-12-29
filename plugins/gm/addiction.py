"""Track behavioral dependencies, tolerance and abstinence periods in play."""

from __future__ import annotations

DAY = 1440
HABITS = {
    "лайки": ("публикации", "постоянно проверяет ленту"),
    "дофамин": ("эфиры", "хочется вернуться в эфир"),
    "внимание": ("известность", "тяжело переносит одиночество"),
    "игра": ("азарт", "мысли снова возвращаются к ставкам"),
    "ember": ("искра", "трудно сосредоточиться"),
}

KEY = "зависимости"

DOSE_RELIEF = 30

TOLERANCE_STEP = 5

CRAVING_DAY = 12

WITHDRAW_AT = 80


def state(party, hero) -> dict:
    bucket = party.world().get(KEY)
    row = bucket.get(hero.name) if isinstance(bucket, dict) else None
    return dict(row) if isinstance(row, dict) else {}


def _save(party, hero, data: dict) -> None:
    world = party.world()
    every = dict(world.get(KEY) or {})
    if data:
        every[hero.name] = data
    else:
        every.pop(hero.name, None)
    if every:
        world[KEY] = every
    else:
        world.pop(KEY, None)
    party.set_world(world)


def _row(party, hero, key: str) -> dict:
    data = state(party, hero)
    row = data.get(key)
    if not isinstance(row, dict):
        row = {"тяга": 0, "толерантность": 0, "чисто_дней": 0, "срывов": 0, "с": 0}
    return row


def level(party, hero, key: str = "") -> int:
    data = state(party, hero)
    if key:
        return int((data.get(key) or {}).get("тяга") or 0)
    return max(
        (int((v or {}).get("тяга") or 0) for v in data.values() if isinstance(v, dict)),
        default=0,
    )


def use(party, hero, key: str, dose: int = 1) -> int:
    if key not in HABITS:
        return 0
    data = state(party, hero)
    row = data.get(key) or {"тяга": 0, "толерантность": 0, "чисто_дней": 0, "срывов": 0}
    row["тяга"] = max(0, int(row.get("тяга") or 0) - DOSE_RELIEF * int(dose))
    row["толерантность"] = int(row.get("толерантность") or 0) + TOLERANCE_STEP * int(
        dose
    )
    row["чисто_дней"] = 0
    now = party.time_now()
    row["с"] = now.total() if now else 0
    data[key] = row
    _save(party, hero, data)
    return int(row["тяга"])


def relapse(party, hero, key: str) -> str:
    if key not in HABITS:
        return ""
    data = state(party, hero)
    row = data.get(key) or {"тяга": 0, "толерантность": 0, "чисто_дней": 0, "срывов": 0}
    row["срывов"] = int(row.get("срывов") or 0) + 1
    row["чисто_дней"] = 0
    row["тяга"] = min(100, int(row.get("тяга") or 0) + 40)
    data[key] = row
    _save(party, hero, data)
    return f"{HABITS[key][0]}: срыв №{row['срывов']} — чистые дни обнулились"


def on_time(
    party, hero, old: int, new: int, slept: bool = False, *, labels=None
) -> list[str]:
    if new <= old or new // DAY <= old // DAY:
        return []
    data = state(party, hero)
    if not data:
        return []
    notes: list[str] = []
    days = max(1, new // DAY - old // DAY)
    for key, row in data.items():
        if key not in HABITS or not isinstance(row, dict):
            continue
        crave = int(row.get("тяга") or 0)
        crave = min(100, crave + CRAVING_DAY * days)
        row["тяга"] = crave
        if crave < WITHDRAW_AT:
            row["чисто_дней"] = int(row.get("чисто_дней") or 0) + days
        if crave >= WITHDRAW_AT and int(row.get("ломка_сказано") or 0) != new // DAY:
            row["ломка_сказано"] = new // DAY
            label = labels["craving"] if labels else "Сильная тяга"
            habit = labels[key] if labels else HABITS[key][0]
            notes.append(f"{hero.name} · {label} · {habit}")
    _save(party, hero, data)
    return notes
