"""Build the same academic choices for Telegram, desktop and mobile clients."""

from . import academy, barter, daily, school, school_records
from .timetable import DAY

PRESETS = {
    "school": ("8-14", 0),
    "college": ("9-15", 500),
    "university": ("9-14", 2000),
    "course": ("18-20", 0),
}


def alerts(party, labels):
    s = party.state
    data = s.get("education")
    if not data or s.get("dead") or s.get("ended") or not daily.enabled(s, "education"):
        return []
    notices = [
        f"{labels['tomorrow']} · {labels['exam']} · {exam['subject']} · {exam['ready']}%"
        for exam in data["exams"]
        if exam["day"] == party.day + 1
    ]
    notices.extend(
        f"{labels['late']} · {task['title']}"
        for task in sorted(data["homework"], key=lambda row: row["due"])
        if not task["done"] and task["due"] <= party.total()
    )
    return notices[:3]


def when_label(labels, minute):
    day = labels["day"].format(day=minute // DAY + 1)
    return f"{day} · {minute // 60 % 24:02d}:{minute % 60:02d}"


def exam_label(labels, exam, day):
    if exam.get("passed"):
        return labels["passed"]
    if exam["day"] == day:
        return labels["today"]
    if exam["day"] == day + 1:
        return labels["tomorrow"]
    return labels["day"].format(day=exam["day"])


def summary(party, labels):
    s = party.state
    parts = [labels["title"]]
    data = s.get("education")
    if data:
        parts.append(labels[data["kind"]])
        top = school.YEARS[data["kind"]]
        if top and data["year"]:
            label = labels["school_year" if data["kind"] == "school" else "year"]
            parts.append(f"{label} {data['year']}/{top}")
        if data["vacation"] > party.total():
            parts.append(labels["vacation"])
        elif school.overlap(party, data):
            parts.append(labels["overlap"])
        if data["absences"]:
            parts.append(f"{labels['absences']} {data['absences']}")
    parts.extend(labels[k] for k in s.get("qualifications", []))
    parts.extend(labels["alumni"] + " · " + labels[k] for k in s.get("diplomas", []))
    return " · ".join(parts)


def choices(party, labels):
    s = party.state
    if s.get("academy"):
        course = s["academy"]["course"]
        if s.get("study_exit") == [s["turn"], s["name"], course]:
            row = s["academy"]
            detail = f"{labels['year']} {row['year']} · {row['progress']}/100"
            yield "stay", labels[course], detail, "stay", course
            yield (
                "confirm_exit",
                labels[course],
                labels["withdraw_loss"],
                "confirm_exit",
                course,
            )
            return
        yield from academy.choices(s, labels)
    yield from general(party, labels)
    if not s.get("academy"):
        yield from academy.choices(s, labels)


def general(party, labels):
    s = party.state
    data = s.get("education")
    if not data:
        for kind, (hours, amount) in PRESETS.items():
            pay = 0 if barter.active(s) else amount
            yield (
                kind,
                labels[kind],
                f"{labels['weekdays']} {hours}"
                + (f" · {labels['stipend']} {pay}" if pay else ""),
                "enroll",
                kind,
            )
        return
    now = party.total()
    day = party.day
    for i, r in enumerate(data["homework"]):
        if not r["done"]:
            deadline = r["due"]
            status = labels["late" if deadline <= now else "due"]
            detail = f"{status} · {when_label(labels, deadline)}"
            yield "submit", r["title"], detail, "submit", str(i)
    for r in data["exams"]:
        note = exam_label(labels, r, day)
        yield (
            "exam",
            r["subject"],
            f"{labels['exam']} · {note} · {labels['ready']} {r['ready']}%",
            "",
            "",
        )
    for when, activity in data["schedule"].items():
        place = data["site"] or labels[data["kind"]]
        yield "schedule", place, " · ".join(filter(None, [when, activity])), "", ""
    if data["site"] and not data["schedule"]:
        yield "site", data["site"], labels["enrolled"], "", ""
    if data["stipend"]:
        when = data["paid"] + school.PERIOD
        yield (
            "stipend",
            labels["stipend"],
            f"{data['stipend']} · {when_label(labels, when)}",
            "",
            "",
        )
    locked = school.frozen(data, now)
    for key, value in data["subjects"].items():
        yield (
            "subject",
            key,
            f"{value}/100" + (" · " + labels["late"] if key in locked else ""),
            "",
            "",
        )
    if data["grades"]:
        yield "marks", labels["marks"], " · ".join(data["grades"]), "", ""
    for task in data["homework"]:
        if task["done"]:
            yield "completed", task["title"], labels["submitted"], "", ""
    if not any(
        data[k]
        for k in (
            "site",
            "schedule",
            "grades",
            "stipend",
            "subjects",
            "exams",
            "homework",
        )
    ):
        yield "status", labels[data["kind"]], labels["enrolled"], "", ""


def card(party, labels):
    s = party.state
    if (
        not daily.enabled(s, "education")
        or s.get("pending_scene")
        or s.get("scene_retry")
    ):
        raise ValueError("education unavailable")
    rows = [
        {
            "kind": kind,
            "title": title,
            "detail": detail,
            "label": " · ".join(filter(None, [title, detail])),
            "available": bool(action),
            "button": labels[action] if action else "",
        }
        for kind, title, detail, action, _ in choices(party, labels)
    ]
    return {
        "kind": "education",
        "tag": f"study-{s['turn']}",
        "вопрос": summary(party, labels),
        "герой": s["name"],
        "варианты": rows,
    }


def command(party, data, labels, *, open_card=False):
    from .campaigns import options
    from .table import require

    s = party.state
    require(
        data.get("hero") == s["name"]
        and "education" in options(s)
        and not s.get("pending_scene")
    )
    if open_card:
        require(
            data.get("created") == s["created_at"] and data.get("revision") == s["turn"]
        )
    else:
        require(
            s.get("study_card") == [s["turn"], s["name"]]
            and data.get("tag") == f"study-{s['turn']}"
        )
    index = data.get("index")
    rows = list(choices(party, labels))
    require(type(index) is int and 0 <= index < len(rows))
    _, _, _, action, key = rows[index]
    require(action)
    return f"education {action} {key}"


def perform(party, arg, labels):
    from .table import require

    s = party.state
    if not arg:
        s["study_card"] = [s["turn"], s["name"]]
        return ""
    action, _, key = arg.partition(" ")
    if action in ("withdraw", "stay", "confirm_exit"):
        require(key and key == s.get("academy", {}).get("course"))
        marker = [s["turn"], s["name"], key]
        s["study_card"] = marker[:2]
        if action == "withdraw":
            s["study_exit"] = marker
            return labels["withdraw_loss"]
        require(s.pop("study_exit", None) == [s["turn"] - 1, s["name"], key])
        if action == "stay":
            return labels["stay"]
        action = "withdraw"
    if action in academy.ACTIONS:
        result = academy.perform(
            s, action, key, labels, needs=daily.enabled(s, "needs")
        )
        s["study_card"] = [s["turn"], s["name"]]
        return result
    if action == "enroll":
        require(not s.get("education") and key in PRESETS)
        hours, amount = PRESETS[key]
        pay = 0 if barter.active(s) else amount
        site = labels[key]
        school_records.enroll(
            s, s, f"{key} | {labels['weekdays']} {hours} | {site} | {pay}"
        )
        return site
    require(action == "submit" and key.isascii() and key.isdigit())
    rows = s.get("education", {}).get("homework", [])
    require(int(key) < len(rows) and not rows[int(key)]["done"])
    task = rows[int(key)]
    task["done"] = True
    return labels["submitted"] + " · " + task["title"]
