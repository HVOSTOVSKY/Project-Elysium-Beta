"""Director-facing records for enrolment, coursework, exams and graduation."""

import re

from . import barter, daily, housing, school, timetable
from .timetable import DAY

RECORDS = {
    word: action
    for action, names in {
        "enroll": "учёба учеба education 通学 就读",
        "year": "класс year 学年 年级",
        "subject": "предмет subject 科目",
        "lesson": "урок уроки lesson 授業 课程",
        "grade": "оценка grade 成績 成绩",
        "homework": "домашка homework 宿題 作业",
        "exam": "экзамен exam 試験 考试",
        "vacation": "каникулы vacation 休暇 假期",
        "schedule": "расписание timetable 時間割 课表",
        "stipend": "стипендия stipend 奨学金 奖学金",
    }.items()
    for word in names.split()
}


def deadline(raw, now):
    value = raw.casefold().strip()
    if m := re.fullmatch(
        r"(?:(?:до )?д(?:ен|н)\w* ?|(?:by )?day |第)(\d{1,5})(?:天)?", value
    ):
        if int(m[1]):
            return int(m[1]) * DAY - 1
    if m := re.fullmatch(r"(?:до |by )?(\d{1,2})[:.](\d\d)", value):
        pos = timetable.minute(m[1], m[2])
        return now + ((pos - now) % DAY or DAY)
    for days, words in enumerate(
        (
            ("tomorrow", "завтра", "明日", "明天"),
            ("day after tomorrow", "послезавтра", "明後日", "后天"),
        ),
        1,
    ):
        if value.removeprefix("до ").removeprefix("by ") in words:
            return (now // DAY + days) * DAY + 540
    if m := re.fullmatch(
        r"(?:через |in )?(\d{1,3}|один|одну|два|две|три|четыре|пять|шесть|семь|восемь|девять|десять)\s*(мин\w*|m(?:in(?:utes?)?)?|分(?:钟)?|ч(?:ас\w*)?|h(?:ours?)?|時間|小时|д(?:н\w*|ень)?|d(?:ays?)?|日|天|недел\w*|weeks?|週間|周)(?:後|后)?",
        value,
    ):
        count = (
            int(m[1])
            if m[1].isdigit()
            else {"одну": 1, "две": 2}.get(m[1])
            or [
                "ноль",
                "один",
                "два",
                "три",
                "четыре",
                "пять",
                "шесть",
                "семь",
                "восемь",
                "девять",
                "десять",
            ].index(m[1])
        )
        unit = m[2][0]
        scale = (
            1
            if unit in "мm分"
            else 60
            if unit in "чh時小"
            else DAY
            if unit in "дd日天"
            else 7 * DAY
        )
        if count:
            return now + count * scale
    raise ValueError("invalid homework deadline")


def enroll(state, sheet, raw):
    from .table import name, require

    parts = [x.strip() for x in raw.split("|")]
    kind = school.institution(name(parts[0], 60))
    site = ""
    schedule = {}
    stipend = None
    for bit in parts[1:]:
        if m := re.fullmatch(
            r"(?:(?:стипендия|stipend|奨学金|奖学金)\s*)?(\d{1,10})", bit, re.I
        ):
            stipend = int(m[1])
            require(stipend <= 10**9 and not (stipend and barter.active(state)))
        else:
            try:
                timetable.window(bit)
            except ValueError:
                require(not site and not re.search(r"\d\s*[-:–]\s*\d", bit))
                site = name(bit, 60)
            else:
                schedule[name(bit, 120)] = ""
    require(len(schedule) <= 4)
    now = school.today(state)
    data = sheet.setdefault("education", school.fresh(now, kind))
    if data["kind"] != kind:
        data.update(
            kind=kind,
            year=0,
            paid=now,
            since=now // DAY + 1,
            window=-1,
            missed_day=-1,
            vacation=0,
            stipend=0,
            schedule={},
            site="",
        )
    if schedule:
        data["schedule"] = schedule
    if site:
        housing.connect(state, site)
        data["site"] = site
    if stipend is not None:
        data["stipend"] = stipend


def year(sheet, value):
    from .table import require

    data = sheet["education"]
    top = school.YEARS[data["kind"]]
    require(top)
    if value in ("-", "reset", "сброс", "リセット", "重置"):
        data["year"] = 0
    elif value.isascii() and value.isdigit():
        require(1 <= int(value) <= top)
        data["year"] = int(value)
    elif value in ("+1", "перевод") and data["year"] < top:
        data["year"] += 1
    else:
        require(
            data["year"] == top
            and value in ("+1", "выпускной", "выпуск", "graduate", "卒業", "毕业")
        )
        kind = "certificate" if data["kind"] == "school" else "degree"
        papers = sheet.setdefault("qualifications", [])
        if kind not in papers:
            papers.append(kind)
        del sheet["education"]


def homework(data, raw, now):
    from .table import name, require

    rows = data["homework"]
    done = re.search(
        r"\s*(?:[|—–-]\s*)?(?:сделан[ао]?|выполнен[ао]?|done|提出済み|完成)$", raw, re.I
    )
    remove = raw.startswith(("-", "–", "—"))
    if done or remove:
        title = (raw[1:] if remove else raw[: done.start()]).strip().casefold()
        require(title)
        pool = [
            r
            for r in rows
            if (remove or not r["done"]) and r["title"].casefold().startswith(title)
        ]
        matches = [r for r in pool if r["title"].casefold() == title] or pool
        require(len(matches) == 1)
        if remove:
            rows.remove(matches[0])
        else:
            matches[0]["done"] = True
        return
    title, sep, limit = raw.partition("|")
    title = name(title, 80)
    require(all(r["done"] or r["title"].casefold() != title.casefold() for r in rows))
    if len(rows) >= 10:
        rows = data["homework"] = [r for r in rows if not r["done"]]
    require(len(rows) < 10)
    rows.append(
        {
            "title": title,
            "subject": school.subject_of(title, data["subjects"]),
            "due": deadline(limit, now) if sep else now + 2 * DAY,
            "done": False,
            "warned": False,
        }
    )


def exam(data, raw, now):
    from .table import name, require

    title, *parts = raw.split("|")
    title = school.match(name(title, 40), data["subjects"])
    day = now // DAY + 2
    ready = 0
    for raw_part in parts:
        bit = raw_part.strip().casefold()
        if bit in ("сегодня", "today", "今日", "今天"):
            day = now // DAY + 1
        elif bit in ("завтра", "tomorrow", "明日", "明天"):
            day = now // DAY + 2
        elif bit in ("послезавтра", "day after tomorrow", "明後日", "后天"):
            day = now // DAY + 3
        elif m := re.fullmatch(r"(?:день |day |第)?(\d{1,5})(?:日目|天)?", bit):
            day = int(m[1])
            require(day > 0)
        elif m := re.fullmatch(r"(?:готовность|ready|準備|准备)\s*(\d{1,3})%?", bit):
            ready = int(m[1])
            require(ready <= 100)
        else:
            raise ValueError("invalid exam")
    rows = [r for r in data["exams"] if r["subject"].casefold() != title.casefold()]
    rows.append({"subject": title, "day": day, "ready": ready})
    data["exams"] = rows[-6:]


def coursework(sheet, data, op, raw, now):
    from .table import name, require

    pattern = (
        r"([^|]+?)[,; ]+(зач[её]т|незач[её]т|pass|fail|合格|不合格|及格|不及格|[1-5])"
        if op == "grade"
        else r"([^|]+?)[,;| ]+([+-]?\d{1,3})%?"
    )
    match = re.fullmatch(pattern, raw, re.I)
    require(match)
    subjects = data["subjects"]
    title = name(match[1], 40)
    if op == "grade" and re.search(r"\d\s*(?:[.,/:+-]|из|of)\s*[1-5]$", raw, re.I):
        # A comma may follow a known numbered course, but cannot split a score.
        known = list(subjects) + [e["subject"] for e in data["exams"]]
        require(any(key.casefold() == title.casefold() for key in known))
    title = school.match(title, subjects)
    require(title in subjects or len(subjects) < 64)
    if op == "subject":
        subjects[title] = max(0, min(100, int(match[2])))
        return
    if op == "lesson":
        require(title not in school.frozen(data, now))
        delta = int(match[2])
    else:
        title = school.match(title, [e["subject"] for e in data["exams"]])
        value = match[2].casefold()
        grade = (
            int(value)
            if value.isdigit()
            else 5
            if value in ("зачет", "зачёт", "pass", "合格", "及格")
            else 2
        )
        data["grades"] = (data["grades"] + [f"{title}: {value}"])[-12:]
        data["exams"] = [e for e in data["exams"] if e["subject"] != title]
        if grade < 4 or title in school.frozen(data, now):
            return
        delta = grade - 2
        school.improve(sheet, title)
    subjects[title] = max(0, min(100, subjects.get(title, 0) + delta))


def record(state, key, raw):
    from .table import name, person, require

    require(daily.enabled(state, "education"))
    word, _, who = key.partition(" ")
    sheet = person(state, name(who, 40) if who else state["name"])
    op = RECORDS[word.casefold()]
    value = raw.casefold()
    now = school.today(state)
    if op == "enroll":
        if value in ("-", "нет", "бросить", "drop", "退学"):
            sheet.pop("education", None)
        else:
            enroll(state, sheet, raw)
        return
    if op in ("year", "schedule", "vacation"):
        require(sheet.get("education"))
    data = sheet.setdefault("education", school.fresh(now))
    if op == "year":
        year(sheet, value)
    elif op == "homework":
        homework(data, raw, now)
    elif op == "exam":
        exam(data, raw, now)
    elif op == "schedule":
        data["schedule"] = timetable.parse(raw)
        if not data["site"]:
            for label in data["schedule"].values():
                if not re.search(
                    r"пар[аы]|лекци|практ|lecture|class|lesson|授業|講義|上课|课程",
                    label,
                    re.I,
                ):
                    data["site"] = name(label, 60)
                    housing.connect(state, data["site"])
                    break
    elif op == "stipend":
        require(
            value == "-"
            or (value.isascii() and value.isdigit() and int(value) <= 10**9)
        )
        data["stipend"] = 0 if value == "-" else int(value)
        require(not data["stipend"] or not barter.active(state))
    elif op == "vacation":
        if value in ("-", "выкл", "конец", "off", "終了", "结束"):
            data["vacation"] = 0
        elif m := re.fullmatch(r"(?:до дня |until day |第)(\d{1,5})(?:天)?", value):
            data["vacation"] = int(m[1]) * DAY
            require(data["vacation"] > now)
        else:
            m = re.fullmatch(
                r"\+?(\d{1,3})(?:\s*(?:д|день|дня|дней|days?|日|天))?", value
            )
            require(m and int(m[1]) > 0)
            data["vacation"] = now + int(m[1]) * DAY
    else:
        coursework(sheet, data, op, raw, now)
