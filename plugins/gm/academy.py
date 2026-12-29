"""Specialist programmes use the hero's existing skills and award scoped qualifications."""

import re

from . import daily, proficiencies

FIELDS = {"medicine": "медицина", "teaching": "учитель", "investigation": "служба"}
SKILLS = {
    "care": "медицина",
    "observe": "внимательность",
    "speak": "убеждение",
    "stealth": "скрытность",
}
COURSES = {
    "medicine": (("care", 20), ("observe", 20), ("care", 40)),
    "teaching": (("speak", 20), ("observe", 20)),
    "investigation": (("observe", 20), ("stealth", 20)),
}
ACTIONS = ("academy", "practicum", "assessment", "advance", "graduate", "withdraw")


def skill(sheet, topic):
    levels = sheet.get("levels", {})
    canonical = SKILLS[topic]
    aliases = [k for k in levels if proficiencies.lookup({}, k)[0] == canonical]
    key = max(aliases, key=levels.get, default=canonical)
    return key, levels.get(key, 0)


def prior_credit(sheet, course):
    topics = {k for k, _ in COURSES[course]}
    return min(100, sum(skill(sheet, topic)[1] // 10 for topic in topics) * 10)


def current(sheet):
    row = sheet["academy"]
    course, year = row["course"], row["year"]
    topic, target = COURSES[course][year - 1]
    key, level = skill(sheet, topic)
    return topic, target, key, level


def choices(sheet, labels):
    row = sheet.get("academy")
    if not row:
        for code, years in COURSES.items():
            if code not in sheet.get("diplomas", []):
                detail = " · ".join(f"{labels[t]} {n}" for t, n in years)
                yield code, labels[code], detail, "academy", code
        return
    course, year = row["course"], row["year"]
    topic, target, _, level = current(sheet)
    passed = year in row["passed"]
    title = labels[course]
    status = f"{labels['specialty']} · {labels['year']} {year}/{len(COURSES[course])} · {row['progress']}/100"
    score = f"{labels[topic]} {level}/{target}"
    if row["progress"] < 100 or (level < target and not passed):
        yield "practicum", title, status + " · " + score, "practicum", course
    else:
        yield "progress", title, status, "", ""
    if not passed:
        yield "assessment", labels["exam"], score, "assessment", course
    else:
        yield (
            "cleared",
            labels["exam"],
            labels[topic] + " · " + labels["cleared"],
            "",
            "",
        )
        if row["progress"] == 100:
            action = "graduate" if year == len(COURSES[course]) else "advance"
            detail = labels["alumni"] + " · " + title
            if action == "advance":
                following, needed = COURSES[course][year]
                detail = f"{labels['year']} {year + 1} · {labels[following]} {needed}"
            yield action, title, detail, action, course
    yield "withdraw", title, labels["withdraw_loss"], "withdraw", course


def perform(sheet, action, course, labels, *, needs):
    from .table import require

    require(
        any(
            (op, key) == (action, course) for _, _, _, op, key in choices(sheet, labels)
        )
    )
    title = labels[course]
    if action == "academy":
        sheet["academy"] = {
            "course": course,
            "year": 1,
            "progress": prior_credit(sheet, course),
            "passed": [],
        }
    elif action == "withdraw":
        del sheet["academy"]
    elif action == "practicum":
        row = sheet["academy"]
        topic, target, key, level = current(sheet)
        if level < target:
            sheet.setdefault("levels", {})[key] = min(target, level + 2)
        row["progress"] = min(
            100, max(row["progress"] + 10, prior_credit(sheet, course))
        )
        if needs:
            data = daily.needs(sheet)
            daily.set_need(sheet, "усталость", min(100, data["усталость"] + 10))
            daily.set_need(sheet, "стресс", max(0, data["стресс"] - 5))
        return f"{title} · {labels[topic]} {skill(sheet, topic)[1]}/{target} · {row['progress']}/100"
    elif action == "assessment":
        row = sheet["academy"]
        topic, target, _, level = current(sheet)
        if level >= target:
            row["passed"].append(row["year"])
            row["progress"] = max(row["progress"], prior_credit(sheet, course))
        status = labels["cleared" if level >= target else "retry_exam"]
        return f"{title} · {labels[topic]} {level}/{target} · {status}"
    elif action == "advance":
        row = sheet["academy"]
        row.update(year=row["year"] + 1, progress=0)
        return f"{title} · {labels['year']} {row['year']}"
    elif action == "graduate":
        sheet.setdefault("diplomas", []).append(course)
        del sheet["academy"]
    return labels[action] + " · " + title


RECORDS = {"академия", "academy", "専門課程", "专业"}
PROGRAMMES = {
    **dict.fromkeys(
        (
            "медицина",
            "полевая медицина",
            "medicine",
            "field medicine",
            "野外医療",
            "野外医疗",
        ),
        "medicine",
    ),
    **dict.fromkeys(("педагогика", "teaching", "教育学"), "teaching"),
    **dict.fromkeys(
        ("расследования", "investigation", "捜査", "侦查"), "investigation"
    ),
}
ENTRIES = {
    **dict.fromkeys(("урок", "lesson", "実習", "实训"), "practicum"),
    **dict.fromkeys(("экзамен", "exam", "試験", "考试"), "assessment"),
    **dict.fromkeys(("перевод", "advance", "進級", "升年级"), "advance"),
    **dict.fromkeys(("выпуск", "диплом", "graduate", "卒業", "毕业"), "graduate"),
    **dict.fromkeys(("отчисление", "withdraw", "退学"), "withdraw"),
}


def record(state, key, value, labels):
    from .table import name, person, require

    require(daily.enabled(state, "education"))
    _, _, who = key.partition(" ")
    sheet = person(state, name(who, 40) if who else state["name"])
    require(not sheet.get("dead") and not state.get("ended"))
    key = value.casefold()
    if key in PROGRAMMES:
        perform(
            sheet,
            "academy",
            PROGRAMMES[key],
            labels,
            needs=daily.enabled(state, "needs"),
        )
        return
    course = sheet.get("academy", {}).get("course")
    require(course and key in ENTRIES)
    action = ENTRIES[key]
    if action == "assessment":
        _, target, _, level = current(sheet)
        require(level >= target)
    perform(sheet, action, course, labels, needs=daily.enabled(state, "needs"))


TOPICS = {
    "medicine": ("field medicine", "полевой медицине", "野外医療", "野外医疗"),
    "teaching": ("teaching", "педагогике", "教育学", "教育学"),
    "investigation": ("investigation", "расследованиям", "捜査", "侦查"),
}


def completed(actor, course, line, *, separate):
    who = re.escape(actor)
    en, ru, ja, zh = TOPICS[course]
    patterns = (
        rf"(?:{who}|you) (?:finished|completed) (?:a|an|the) (?:academy|{en}) (?:lesson|class|practical)",
        rf"(?:{who}|ты|вы) (?:завершил[аи]?|закончил[аи]?|прош[её]л|прошл[аи]) (?:занятие|урок|практику) (?:в академии|по {ru})",
        rf"(?:{who}|あなた)(?:は|が)(?:専門課程|{ja})の(?:実習|授業)を(?:終えた|修了した)",
        rf"(?:{who}|你)完成了(?:专业课程|{zh})(?:实训|课程)",
    )
    if not separate:
        patterns += (
            rf"(?:{who}|you) (?:finished|completed) (?:a|the) (?:lesson|class)",
            rf"(?:{who}|ты|вы) (?:завершил[аи]?|закончил[аи]?) (?:занятие|урок)",
            rf"(?:{who}|あなた)(?:は|が)(?:実習|授業)を終えた",
            rf"(?:{who}|你)完成了(?:实训|课程)",
        )
    return any(re.fullmatch(pattern, line, re.I) for pattern in patterns)


def feedback(state, sheet, sentences, labels):
    row = sheet.get("academy")
    if not row or sheet.get("dead") or state.get("ended"):
        return
    last = state["history"][-1]
    verb = (last.get("resolved") or last["action"]).partition(" ")[0]
    if verb not in {"look", "talk", "meet", "try", "scene", "wait", "travel", "work"}:
        return
    if last.get("unheard") or any(
        not roll.get("success") for roll in state.get("rolls", [])
    ):
        return
    if not any(op == "practicum" for _, _, _, op, _ in choices(sheet, labels)):
        return
    if any(
        completed(
            sheet["name"], row["course"], line, separate=bool(sheet.get("education"))
        )
        for line in sentences
    ):
        perform(
            sheet,
            "practicum",
            row["course"],
            labels,
            needs=daily.enabled(state, "needs"),
        )
