"""Academic progress, attendance and deadlines on the shared campaign clock."""

import re

from . import academy, bank, barter, daily, employment, proficiencies, timetable
from .timetable import DAY

YEARS = {"school": 11, "college": 4, "university": 6, "course": 0}
PERIOD = 28 * DAY


def institution(title):
    key = title.casefold()
    for kind, pattern in (
        ("school", r"школ|лице[йя]|гимнази|\bschool\b|学校|高校"),
        ("college", r"колледж|\bcollege\b|短大|专科|大专"),
        (
            "university",
            r"универ|институт|академ|вуз|university|institute|academy|大学|學院|学院",
        ),
        ("course", r"курс|кружок|студи|секци|course|club|studio|講座|课程"),
    ):
        if re.search(pattern, key):
            return kind
    raise ValueError("unknown institution")


def fresh(now, kind="course"):
    return {
        "kind": kind,
        "site": "",
        "schedule": {},
        "subjects": {},
        "homework": [],
        "exams": [],
        "grades": [],
        "year": 0,
        "since": now // DAY + 1,
        "paid": now,
        "stipend": 0,
        "absences": 0,
        "missed_day": -1,
        "window": -1,
        "vacation": 0,
        "practice": -1,
    }


def today(state):
    return state["hour"] * 60 + state.get("minute", 0)


def frozen(data, now):
    return {
        r["subject"]
        for r in data["homework"]
        if r["subject"] and not r["done"] and r["due"] <= now
    }


def penalty(state, sheet, trait):
    data = sheet.get("education")
    if not data or not daily.enabled(state, "education"):
        return 0
    now = today(state)
    if frozen(data, now) or (
        data["missed_day"] == now // DAY and trait in ("ум", "дух", "нрав")
    ):
        return -1
    return 0


def windows(party, data, old, new):
    first = employment.first_day(party)
    spans = [timetable.window(k) for k in data["schedule"]]
    for day in range(max(0, old // DAY - 1), new // DAY + 1):
        for span in sorted(spans, key=lambda item: item.start):
            start = DAY * day + span.start
            end = start + span.length
            if start <= new and end > old and span.applies(day + 1, first):
                yield start, end


def overlap(party, data):
    if not daily.enabled(party.state, "jobs"):
        return False
    now = party.total()
    for start, end in windows(party, data, now, now + 7 * DAY):
        if start < data["vacation"]:
            continue
        for job in employment.contracts(party.state):
            if any(
                a < end for a, _ in employment.windows(party, job, start, end + DAY)
            ):
                return True
    return False


def on_site(party, data):
    return not data["site"] or employment.same_site(
        party.state["location"], data["site"]
    )


def stipend_at(party, sheet, new):
    """Time of the last instalment in the payment due by this boundary."""
    data = sheet.get("education")
    if (
        not data
        or not daily.enabled(party.state, "education")
        or not data["stipend"]
        or barter.active(party.state)
    ):
        return None
    periods = (new - data["paid"]) // PERIOD
    return data["paid"] + PERIOD * periods if periods > 0 else None


def settle(party, sheet, old, new, labels):
    data = sheet.get("education")
    if not data or new <= old or not daily.enabled(party.state, "education"):
        return
    for start, _ in windows(party, data, old, new):
        if start < data["vacation"] or start <= data["window"]:
            continue
        data["window"] = start
        if on_site(party, data):
            yield labels["class_now"]
        else:
            data["absences"] += 1
            data["missed_day"] = start // DAY + 1
            yield labels["missed"] + " · " + data["site"]
    at = stipend_at(party, sheet, new)
    if at is not None:
        amount = data["stipend"] * ((at - data["paid"]) // PERIOD)
        data["paid"] = at
        sheet["coins"] += amount
        bank.entry(party, "stipend", amount, sheet=sheet, at=data["paid"])
        yield f"{labels['stipend']} +{amount}"
    for task in data["homework"]:
        if not task["done"] and not task["warned"] and task["due"] <= new:
            task["warned"] = True
            yield labels["late"] + " · " + task["title"]
    for exam in data["exams"]:
        if old < (exam["day"] - 1) * DAY <= new:
            yield labels["exam"] + " · " + exam["subject"]


def visit(party, verb, labels):
    data = party.state.get("education")
    if (
        not data
        or not daily.enabled(party.state, "education")
        or verb not in ("look", "travel", "wait", "scene", "talk", "try", "meet")
    ):
        return ""
    now = party.total()
    if (
        data["practice"] == party.day
        or now < data["vacation"]
        or not on_site(party, data)
        or not any(windows(party, data, now, now))
    ):
        return ""
    blocked = frozen(data, now)
    for key, value in sorted(data["subjects"].items()):
        if value < 100 and key not in blocked:
            data["practice"] = party.day
            data["subjects"][key] += 1
            return f"{labels['title']} · {key} +1"
    return ""


def stem(word):
    text = word.casefold().replace("ё", "е")
    return text[: max(4, len(text) - 2)] if re.fullmatch("[а-я]+", text) else text


def match(title, subjects):
    exact = next((k for k in subjects if title.casefold() == k.casefold()), None)
    if exact:
        return exact
    hits = [k for k in subjects if stem(title) == stem(k)]
    return hits[0] if len(hits) == 1 else title


def subject_of(text, subjects):
    tokens = {stem(t) for t in re.findall(r"\w+", text)}
    hits = [
        k
        for k in subjects
        if stem(k) in tokens
        or (re.search(r"[一-鿿ぁ-ヿ]", k) and k in text)
        or re.search(r"(?<!\w)" + re.escape(k) + r"(?!\w)", text, re.I)
    ]
    return hits[0] if len(hits) == 1 else ""


def improve(sheet, key):
    for skill, level in sheet.get("levels", {}).items():
        if (
            stem(skill) == stem(key)
            or proficiencies.lookup({}, skill)[0] == proficiencies.lookup({}, key)[0]
        ):
            if level < 100:
                sheet["levels"][skill] += 1
            return


def feedback(state, actor, narration, *, labels=None):
    from .table import person

    if not daily.enabled(state, "education"):
        return
    sheet = person(state, actor)
    data = sheet.get("education")
    if not data and not sheet.get("academy"):
        return
    prose = re.sub(
        r'«[^»]*»|“[^”]*”|"[^"]*"|「[^」]*」|『[^』]*』|‘[^’]*’', " ", narration
    )
    sentences = [
        s.strip()
        for s in re.split(r"[.!。！\n]+|(?<=[?？])", prose)
        if s.strip() and not s.strip().endswith(("?", "？"))
    ]
    if labels and sheet.get("academy"):
        academy.feedback(state, sheet, sentences, labels)
    if not data:
        return
    exams = {
        r["subject"]: r for r in data["exams"] if r["day"] == state["hour"] // 24 + 1
    }
    if not exams:
        return
    who = re.escape(actor)
    patterns = (
        rf"{who} (?:сдал[аи]? (?:экзамен|зач[её]т)(?: по)?|passed (?:the )?exam(?: in)?)(?: (.+))?",
        rf"{who}(?:は|が)?(?:([\w -]+?)の)?試験に(?:合格した|受かった)",
        rf"{who}通过了([\w -]+?)?考试",
    )
    for sentence in sentences:
        for pattern in patterns:
            if not (found := re.fullmatch(pattern, sentence.strip(), re.I)):
                continue
            if found[1]:
                key = match(found[1].strip(), exams)
            elif len(exams) == 1:
                key = next(iter(exams))
            else:
                continue
            if key in exams:
                exams[key]["passed"] = True
            break
