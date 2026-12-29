"""Validate classic student records before writing the destination profile."""

import re

from plugins.gm import barter, housing, school, timetable
from plugins.gm.table import name, require
from tools.campaign_finance import number


def flag(row, key):
    value = row.get(key, False)
    require(type(value) is bool)
    return value


def sequence(row, key, limit):
    items = row.get(key, [])
    require(isinstance(items, list) and len(items) <= limit)
    return items


def restore(state, sheet, world):
    ledger = world.get("учёба", {})
    require(isinstance(ledger, dict))
    raw = ledger.get(sheet["name"], {})
    require(isinstance(raw, dict))
    if not raw:
        return
    kind = school.institution(name(raw.get("заведение", "курсы"), 60))
    data = school.fresh(school.today(state), kind)
    for field, key in (
        ("since", "старт"),
        ("paid", "выплата"),
        ("absences", "прогулы"),
        ("vacation", "каникулы"),
        ("stipend", "стипендия"),
        ("window", "пары"),
        ("missed_day", "прогул_день"),
    ):
        data[field] = number(raw, key, data[field], -1 if data[field] < 0 else 0)
    require(not data["stipend"] or not barter.active(state))
    data["year"] = number(raw, "класс", high=school.YEARS[kind])
    if raw.get("место", "") != "":
        site = data["site"] = name(raw["место"], 60)
        if site not in state["map"]:
            housing.connect(state, site)
    schedule = raw.get("расписание", {})
    require(isinstance(schedule, dict) and len(schedule) <= 32)
    for when, label in schedule.items():
        key = name(when, 120)
        timetable.window(key)
        data["schedule"][key] = name(label, 240) if label != "" else ""
    subjects = raw.get("предметы", {})
    require(isinstance(subjects, dict) and len(subjects) <= 64)
    for key in subjects:
        data["subjects"][name(key, 40)] = number(subjects, key, high=100)
    for row in sequence(raw, "домашки", 10):
        require(isinstance(row, dict) and "до" in row)
        data["homework"].append(
            {
                "title": name(row.get("что"), 80),
                "due": number(row, "до"),
                "subject": name(row["предмет"], 40) if row.get("предмет") else "",
                "done": flag(row, "сделана"),
                "warned": flag(row, "напомнено"),
            }
        )
    for row in sequence(raw, "экзамены", 6):
        require(isinstance(row, dict))
        data["exams"].append(
            {
                "subject": name(row.get("предмет"), 40),
                "day": number(row, "день", low=1),
                "ready": number(row, "готовность", high=100),
                "passed": flag(row, "сдача_отмечена"),
            }
        )
    for mark in sequence(raw, "оценки", 12):
        value = name(mark, 60)
        require(re.fullmatch(r"[^:]{1,40}:\s*(?:[1-5]|(?:не)?зач[её]т)", value, re.I))
        data["grades"].append(value)
    practice = world.get("учёба_практика", {})
    require(isinstance(practice, dict))
    marker = practice.get(sheet["name"], {})
    require(isinstance(marker, dict))
    data["practice"] = number(marker, "день", -1, -1)
    sheet["education"] = data
