"""Resolve contracts against the shared campaign clock and personal payroll records."""

from . import bank, barter, daily, hours, routines, timetable
from .sites import same_site
from .timetable import DAY, Window


def contracts(sheet):
    return ([sheet["job"]] if sheet.get("job") else []) + sheet.get("other_jobs", [])


def schedule(label):
    if not label:
        raise ValueError("missing schedule")
    parsed = hours.parse(label)
    if parsed:
        start, end, weekdays = parsed
        return Window(
            "weekday" if weekdays else "all", 0, start, (end - start) % DAY or DAY
        )
    return timetable.window(label)


def window(job):
    if job.get("hours"):
        return schedule(job["hours"])
    return Window(
        "weekday" if job.get("weekdays", True) else "all",
        0,
        job["start"],
        (job["end"] - job["start"]) % DAY or DAY,
    )


def identity(job):
    return ("подработка" if job.get("gig") else "работа") + "|" + job["name"].casefold()


def first_day(party):
    if "work_week_start" in party.state:
        return party.state["work_week_start"]
    return routines.first_weekday(party)


def windows(party, job, old, new, *, income=False):
    span = window(job)
    first = first_day(party)
    for day in range(max(0, old // DAY - 1), new // DAY + 1):
        start = day * DAY + span.start
        due = start if income else start + span.length
        if old < due <= new and span.applies(day + 1, first):
            yield start, due


def counted(sheet, job, end):
    if sheet.get("shift_ends", {}).get(identity(job), -1) >= end:
        return True
    # Earlier public versions stored the completion day of a manual shift.
    return job.get("paid") == end // DAY + 1


def scheduled(hero):
    for job in contracts(hero):
        span = window(job)
        if span.length < DAY:
            yield job, span


def starts(party, hero, job, span, *, days):
    """Future starts on the campaign calendar, excluding previously paid windows."""
    now = party.total()
    for at, _ in windows(party, job, now, now + days * DAY, income=True):
        if not counted(hero, job, at + span.length):
            yield at


def remaining(party, job):
    s = party.state
    now = party.total()
    if job["site"] and not same_site(s["location"], job["site"]):
        return 0
    for start, end in windows(party, job, now, now + DAY):
        if start <= now and not counted(s, job, end):
            return end - now
    return 0


def selected(sheet, arg):
    jobs = contracts(sheet)
    if not arg and len(jobs) == 1:
        return jobs[0]
    if arg.isascii() and arg.isdigit() and 1 <= int(arg) <= len(jobs):
        return jobs[int(arg) - 1]
    raise ValueError("select a contract")


def sync(sheet):
    for job in contracts(sheet):
        job.update(
            experience=sheet["seniority"],
            access=1 + sheet["seniority"] // 10,
            missed=sheet["missed_shifts"],
        )


def remember(sheet):
    current = sheet.get("job", {})
    sheet.setdefault("seniority", current.get("experience", 0))
    sheet.setdefault("missed_shifts", current.get("missed", 0))


def remove(sheet, job):
    remember(sheet)
    if sheet.get("career", {}).get("job") == job["name"]:
        del sheet["career"]
    jobs = [row for row in contracts(sheet) if row is not job]
    sheet.pop("job", None)
    sheet.pop("other_jobs", None)
    if jobs:
        sheet["job"] = jobs[0]
        if len(jobs) > 1:
            sheet["other_jobs"] = jobs[1:]


def due(party, sheet, old, new):
    if not daily.enabled(party.state, "jobs") or barter.active(party.state):
        return []
    events = []
    for row in sheet.get("incomes", []):
        events.extend(
            (at, "income", row) for _, at in windows(party, row, old, new, income=True)
        )
    for job in contracts(sheet):
        for _, end in windows(party, job, old, new):
            if end <= job.get("since", -1) or counted(sheet, job, end):
                continue
            if not job["site"] and job.get("manual_end") != end:
                continue
            events.append((end, "shift", job))
    return sorted(events, key=lambda e: e[0])


def settle(party, sheet, old, new, labels):
    from . import career
    from .life import bonus_of

    for at, kind, row in due(party, sheet, old, new):
        pay = row["pay"]
        if kind == "shift":
            if row not in contracts(sheet):
                continue
            remember(sheet)
            ends = sheet.setdefault("shift_ends", {})
            key = identity(row)
            ends.pop(key, None)
            ends[key] = at
            if len(ends) > 40:
                del ends[next(iter(ends))]
            manual = row.pop("manual_end", None) == at
            if not manual and not same_site(party.state["location"], row["site"]):
                career.credit(sheet, row, False)
                sheet["missed_shifts"] += 1
                sync(sheet)
                yield f"{labels['missed']} · {row['name']}"
                continue
            career.credit(sheet, row, True)
            pay += bonus_of(pay, sheet["seniority"])
            sheet["seniority"] += 1
            if row.get("gig"):
                remove(sheet, row)
            sync(sheet)
        sheet["coins"] += pay
        bank.entry(party, kind, pay, sheet=sheet, at=at)
        yield f"{row['name']} · +{pay}"


RECORDS = {
    **dict.fromkeys(("работа", "job", "仕事", "工作"), "работа"),
    **dict.fromkeys(("подработка", "gig", "単発", "兼职"), "подработка"),
    **dict.fromkeys(("доход", "income", "収入", "收入"), "доход"),
}


def register(state, sheet, kind, title, label, pay, site, *, imported=False):
    from . import career, housing
    from .table import require

    jobs = contracts(sheet)
    incomes = sheet.get("incomes", [])
    require(len(jobs) + len(incomes) < 40)
    require(all(row["name"].casefold() != title.casefold() for row in jobs + incomes))
    require(
        kind in ("работа", "подработка", "доход") and not (pay and barter.active(state))
    )
    span = schedule(label)
    job = {"name": title, "hours": label, "pay": pay}
    if kind == "доход":
        sheet.setdefault("incomes", []).append(job)
        return job
    job.update(
        site=site,
        start=span.start,
        end=(span.start + span.length) % DAY,
        weekdays=span.group == "weekday",
        gig=kind == "подработка",
    )
    if not imported:
        career.start(sheet, job)
        job["since"] = state["hour"] * 60 + state.get("minute", 0)
    if site and (not imported or site not in state["map"]):
        housing.connect(state, site)
    remember(sheet)
    if not jobs:
        sheet["job"] = job
    else:
        sheet.setdefault("other_jobs", []).append(job)
    sync(sheet)
    return job


def record(state, key, raw):
    from .table import name, person, require

    keyword, _, who = key.partition(" ")
    kind = RECORDS[keyword.casefold()]
    sheet = person(state, name(who, 40))
    require(daily.enabled(state, "jobs") and not barter.active(state))
    if raw.startswith("- "):
        title = name(raw[2:].strip(), 60).casefold()
        rows = sheet.get("incomes", []) if kind == "доход" else contracts(sheet)
        found = next((j for j in rows if j["name"].casefold() == title), None)
        require(found)
        if kind == "доход":
            rows.remove(found)
        else:
            require(bool(found.get("gig")) == (kind == "подработка"))
            remove(sheet, found)
        return
    fields = [field.strip() for field in raw.split("|")]
    require(len(fields) in (3, 4))
    title, label, amount = fields[:3]
    require(amount.isascii() and amount.isdigit() and 0 < int(amount) <= 10**9)
    site = name(fields[3], 60) if len(fields) == 4 else ""
    register(state, sheet, kind, name(title, 60), name(label, 120), int(amount), site)
