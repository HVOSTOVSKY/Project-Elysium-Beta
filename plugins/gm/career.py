"""One active career per hero, anchored to a permanent contract."""

import re
from zlib import crc32

from . import academy, barter, daily, employment, proficiencies

TRACKS = {
    "медицина": (
        r"медсестр|санитар|фельдшер|врач|доктор|nurse|physician|doctor|medic|医師|看護|医生|护士",
        "медицина",
    ),
    "учитель": (
        r"учител|преподавател|воспитател|teacher|tutor|educator|教師|先生|老师|教师",
        "убеждение",
    ),
    "служба": (
        r"полиц|следовател|оперуполном|детектив|инспектор|прокурор|судья|охранн|военн|офицер|начальник|руководител|директор|police|inspector|detective|guard|officer|警察|警官|侦探|探偵",
        "внимательность",
    ),
    "офис": (
        r"секретар|ассистент|референт|менеджер|бухгалтер|аналитик|программист|юрист|клерк|офисн|администратор|дизайнер|маркетолог|журналист|secretary|clerk|manager|office|analyst|assistant|accountant|秘書|秘书|事務|文员",
        "внимательность",
    ),
    "прислуга": (
        r"горничн|уборщиц|няня|домработниц|сиделк|maid|cleaner|housekeep|nanny|家政|清掃|保洁",
        "уборка",
    ),
    "сервис": ("", "готовка"),
    "подработка": ("", "выносливость"),
}
PAPERS = {
    "медицина": (1, "degree"),
    "учитель": (1, "degree"),
    "офис": (2, "certificate"),
    "служба": (2, "degree"),
}
QUALIFICATIONS = {
    **dict.fromkeys(("диплом", "degree", "diploma", "学位", "学位证"), "degree"),
    **dict.fromkeys(("аттестат", "certificate", "卒業証書", "毕业证"), "certificate"),
}


def track(job):
    if job.get("gig"):
        return "подработка"
    return next(
        k for k, (pattern, _) in TRACKS.items() if re.search(pattern, job["name"], re.I)
    )


def start(sheet, job):
    if not job.get("gig") and not sheet.get("career"):
        sheet["career"] = {
            "job": job["name"],
            "track": track(job),
            "step": 0,
            "growth": 0,
            "risk": 0,
        }


def attached(sheet):
    title = sheet.get("career", {}).get("job")
    return next(
        (
            job
            for job in employment.contracts(sheet)
            if job["name"] == title and not job.get("gig")
        ),
        None,
    )


def credit(sheet, job, worked):
    if attached(sheet) is not job:
        if worked:
            start(sheet, job)
        return
    row = sheet["career"]
    if worked:
        row["growth"] = min(100, row["growth"] + 8)
        row["risk"] = max(0, row["risk"] - 5)
    else:
        row["risk"] = min(100, row["risk"] + 15)


def missing(sheet):
    row = sheet["career"]
    if any(academy.FIELDS.get(k) == row["track"] for k in sheet.get("diplomas", [])):
        return ""
    need = PAPERS.get(row["track"])
    if (
        need
        and need[0] <= row["step"] + 1
        and not {need[1], "degree"}.intersection(sheet.get("qualifications", []))
    ):
        return need[1]
    return ""


def ready(sheet):
    row = sheet.get("career")
    return bool(
        row
        and row["growth"] == 100
        and row["step"] < 3
        and attached(sheet)
        and not missing(sheet)
    )


def rank(row, labels):
    title = row["job"]
    key = (
        "ranks_f"
        if "ranks_f" in labels and title.casefold().endswith(("а", "я"))
        else "ranks"
    )
    return labels[key][row["step"]].format(job=title)


def summary(sheet, labels):
    if not attached(sheet):
        return []
    row = sheet["career"]
    parts = [
        rank(row, labels),
        f"{labels['growth']} {row['growth']}/100",
        f"{labels['risk']} {row['risk']}/100",
    ]
    if row["step"] < 3 and (paper := missing(sheet)):
        parts.append(labels["requires"].format(paper=labels[paper]))
    return parts


def history(sheet, action):
    events = sheet.setdefault("career_history", [])
    row = sheet["career"]
    events.append({"action": action, "job": row["job"], "step": row["step"]})
    del events[:-8]


def change(sheet, action):
    from .table import require

    job = attached(sheet)
    require(job)
    row = sheet["career"]
    if action == "promote":
        require(ready(sheet))
        row.update(step=row["step"] + 1, growth=0, risk=row["risk"] // 2)
        job["pay"] = job["pay"] * 5 // 4
    elif action == "demote":
        require(row["step"] > 0)
        row.update(step=row["step"] - 1, growth=row["growth"] // 2, risk=0)
        job["pay"] = job["pay"] * 4 // 5
    elif action == "growth":
        row["growth"] = min(100, row["growth"] + 25)
    elif action == "reset":
        history(sheet, action)
        del sheet["career"]
        return
    else:
        require(action == "fire")
        history(sheet, action)
        employment.remove(sheet, job)
        return
    history(sheet, action)


RECORDS = {
    **dict.fromkeys(("карьера", "career", "経歴", "职业"), "career"),
    **dict.fromkeys(("повышение", "promotion", "昇進", "晋升"), "promote"),
    **dict.fromkeys(("понижение", "demotion", "降格", "降职"), "demote"),
    **dict.fromkeys(("грамота", "credential", "学歴", "学历"), "paper"),
}
ACTIONS = {
    **dict.fromkeys(("рост", "growth", "成長", "成长"), "growth"),
    **dict.fromkeys(("сброс", "reset", "リセット", "重置"), "reset"),
    **dict.fromkeys(("увольнение", "fire", "解雇", "辞退"), "fire"),
    **dict.fromkeys(("повысить", "promote", "昇進", "晋升"), "promote"),
    **dict.fromkeys(("понизить", "demote", "降格", "降职"), "demote"),
}


def enabled(state):
    return daily.enabled(state, "jobs") and not barter.active(state)


def record(state, key, value):
    from .table import name, person, require

    require(enabled(state))
    keyword, _, who = key.partition(" ")
    sheet = person(state, name(who, 40))
    action = RECORDS[keyword.casefold()]
    value = value.casefold()
    if action == "paper":
        require(value in QUALIFICATIONS)
        papers = sheet.setdefault("qualifications", [])
        if QUALIFICATIONS[value] not in papers:
            papers.append(QUALIFICATIONS[value])
        return
    if action == "career":
        require(value in ACTIONS)
        action = ACTIONS[value]
    else:
        require(value in ("да", "yes", "はい", "是"))
    change(sheet, action)


def alerts(party, labels):
    sheet = party.state
    if not enabled(sheet) or sheet.get("dead") or sheet.get("ended"):
        return []
    now = party.total()
    upcoming = []
    for job in employment.contracts(sheet):
        for start, end in employment.windows(party, job, now, now + 1530):
            if start > now + 90 or employment.counted(sheet, job, end):
                continue
            site = job.get("site")
            if now < start:
                key = "upcoming"
            elif site and not employment.same_site(sheet["location"], site):
                key = "late"
            elif job.get("gig"):
                key = "gig_active"
            else:
                continue
            message = labels[key].format(job=job["name"], minutes=start - now)
            if site and key != "gig_active":
                message += " · " + site
            upcoming.append((start, message))
    messages = [message for _, message in sorted(upcoming)[:3]]
    if attached(sheet) and sheet["career"]["risk"] >= 80:
        messages.append(labels["warning"].format(risk=sheet["career"]["risk"]))
    return messages


def events(job, kind, labels):
    if kind == "сервис" and not re.search(
        r"повар|кухн|официант|бариста|кондитер|cook|chef|waiter|waitress|barista|料理|調理|厨师|服务员",
        job["name"], re.I,
    ):
        return labels["general_events"]
    return labels["events"][kind]


def visit(party, verb, labels):
    sheet = party.state
    if (
        not enabled(sheet)
        or sheet.get("dead")
        or verb not in ("travel", "wait", "look", "scene", "talk", "meet", "try")
    ):
        return
    for job in employment.contracts(sheet):
        if not job["site"] or not (left := employment.remaining(party, job)):
            continue
        start = party.total() + left - employment.window(job).length
        kind = sheet["career"]["track"] if attached(sheet) is job else track(job)
        skill = TRACKS[kind][1]
        for key, level in sheet.get("levels", {}).items():
            if proficiencies.lookup({}, key)[0] == skill and 0 < level < 85:
                marks = sheet.setdefault("work_practice", {})
                if marks.get(skill) != party.day:
                    marks[skill] = party.day
                    sheet["levels"][key] += 1
                break
        if sheet.get("work_window") != start:
            sheet["work_window"] = start
            seed = crc32(f"{sheet['name']}|{job['name']}|{start}".encode())
            options = events(job, kind, labels)
            sheet["_work_event"] = {
                "turn": sheet["turn"],
                "text": labels["cue"].format(
                    job=job["name"], event=options[seed % len(options)]
                ),
            }
        break


def feedback(state, actor, narration):
    """Recognise explicit completed actions only, never the player's prompt or choices."""
    from .table import person

    if not enabled(state):
        return
    sheet = person(state, actor)
    if not attached(sheet):
        return
    row = sheet["career"]
    who = re.escape(sheet["name"])
    praise = rf"(?:(?:the )?(?:manager|supervisor|boss) praised {who}|(?:начальник|директор|руководитель) похвалил[а]? {who}|上司が{who}を褒めた|主管表扬了{who})"
    misconduct = rf"{who}(?: insulted (?:a |the )?(?:customer|client|colleague)| нагрубил[а]? (?:клиенту|коллеге|покупателю)|が客を侮辱した|辱骂了顾客)"
    day = state["hour"] // 24 + 1
    prose = re.sub(r'«[^»]*»|“[^”]*”|"[^"]*"|「[^」]*」', " ", narration)
    for sentence in re.split(r"[.!。！\n]+", prose):
        if row.get("praised") != day and re.fullmatch(praise, sentence.strip(), re.I):
            row.update(praised=day, growth=min(100, row["growth"] + 10))
        if row.get("scandal") != day and re.fullmatch(
            misconduct, sentence.strip(), re.I
        ):
            row.update(scandal=day, risk=min(100, row["risk"] + 20))
