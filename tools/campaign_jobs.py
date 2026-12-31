"""Migrate contracts and progression without importing private employment notes."""

from plugins.gm import career, commute, employment, pace, shift_play
from plugins.gm.campaigns import Party, checked, public
from plugins.gm.table import name, require
from tools.campaign_finance import number


def restore_alarm(state, sheet, value, world):
    calendar = world.get("календарь", {})
    if not isinstance(calendar, dict):
        calendar = {}
    alarms = calendar.get("автобудильники", {})
    require(isinstance(alarms, dict))
    pref = alarms.get(sheet["name"], {})
    require(isinstance(pref, dict))
    legacy = calendar if not state.get("heroes") and "автобудильники" not in calendar else {}
    if pref.get("выкл") or legacy.get("будильник_выкл"):
        sheet["work_alarm_off"] = True
    elif value:
        require(isinstance(value, str) and len(value) == 5 and pace.CLOCK.fullmatch(value))
        if pref.get("ручной") or value != pref.get("время", legacy.get("будильник")):
            sheet["alarm"] = value


def restore(state, sheet, jobs, world):
    ledger = world.get("работы", {})
    require(isinstance(ledger, dict))
    record = ledger.get(sheet["name"], {})
    require(isinstance(record, dict) and len(jobs) <= 40)
    papers = world.get("грамоты", {})
    require(isinstance(papers, dict))
    rows = papers.get(sheet["name"], [])
    require(isinstance(rows, list) and all(isinstance(row, dict) for row in rows))
    qualifications = {
        career.QUALIFICATIONS.get(row.get("вид"))
        for row in rows
        if isinstance(row.get("вид"), str)
    }
    if qualifications - {None}:
        sheet["qualifications"] = sorted(qualifications - {None})
    careers = world.get("карьера", {})
    require(isinstance(careers, dict))
    previous = careers.get(sheet["name"], {})
    require(isinstance(previous, dict))
    if not record and not jobs:
        return bool(previous)
    sheet["seniority"] = number(record, "стаж")
    sheet["missed_shifts"] = number(record, "прогулы")
    marks = record.get("смены")
    require(marks is None or isinstance(marks, dict))
    for row in jobs:
        require(isinstance(row, dict))
        kind = row.get("kind", "работа")
        title = name(row["name"], 60)
        require("pay" in row)
        job = employment.register(
            state,
            sheet,
            kind,
            title,
            name(row["when"], 120),
            number(row, "pay"),
            public(checked(row.get("place", ""), 300)),
            imported=True,
        )
        if kind == "доход":
            continue
        key = employment.identity(job)
        end = (
            number(marks, key, 0)
            if marks is not None
            else number(record, "последняя", 0, -1)
        )
        # The legacy field identified an exact end time, not a cutoff
        # covering every earlier contract. Preserve per-job marks as given.
        if end > 0 and (
            marks is not None or any(employment.windows(Party(state), job, end - 1, end))
        ):
            sheet.setdefault("shift_ends", {})[key] = end
    restore_shift(state, sheet, world)
    row = previous
    if row and row.get("профессия"):
        title = name(row["профессия"], 60)
        job = next(
            (
                j
                for j in employment.contracts(sheet)
                if not j.get("gig") and j["name"].casefold() == title.casefold()
            ),
            None,
        )
        if job:
            career.start(sheet, job)
            track = row.get("род")
            if (
                isinstance(track, str)
                and track in career.TRACKS
                and track != "подработка"
            ):
                sheet["career"]["track"] = track
            sheet["career"].update(
                step=number(row, "ступень", high=3),
                growth=number(row, "рост", high=100),
                risk=number(row, "провал", high=100),
            )
            for old, new in (("похвала_день", "praised"), ("провал_день", "scandal")):
                if old in row:
                    sheet["career"][new] = number(row, old)
    events = record.get("события")
    if isinstance(events, dict) and "смена" in events:
        sheet["work_window"] = number(events, "смена")
    practice = world.get("практика", {})
    if isinstance(practice, dict):
        for _, skill in career.TRACKS.values():
            if skill in practice:
                sheet.setdefault("work_practice", {})[skill] = number(practice, skill)
    return bool(previous and not sheet.get("career"))


def restore_shift(state, sheet, world):
    """Recover a current decision from trusted fields and regenerate its buttons."""
    party = Party({**state, **sheet})
    hero = sheet["name"]
    active = world.get("смена_эпизоды")
    card = world.get("карточка_выбора")
    marks = world.get("смена_спрошена_карточкой")
    asked = (
        marks.get(hero)
        if isinstance(marks, dict)
        else marks
        if not state.get("heroes")
        else None
    )
    pending = None
    for job in employment.contracts(sheet):
        span = commute.window(party, job)
        if not span:
            continue
        start, end = span
        stamp = f"{min(start, party.total()) // employment.DAY + 1}:{job['name']}"
        if asked == stamp:
            sheet.setdefault("shift_asked", {})[employment.identity(job)] = end
        if (
            isinstance(active, dict)
            and active.get("герой") == hero
            and active.get("работа") == job["name"]
        ):
            left = active.get("осталось")
            if (
                type(left) is int
                and 1 <= left <= shift_play.STEPS
                and active.get("всего") == shift_play.STEPS
                and employment.remaining(party, job)
            ):
                pending = (job, shift_play.STEPS + 1 - left)
                break
        if (
            isinstance(card, dict)
            and card.get("вид") == "смена"
            and card.get("герой") == hero
            and card.get("работа") == job["name"]
            and card.get("окно") == stamp
            and isinstance(card.get("варианты"), list)
            and card["варианты"]
        ):
            pending = (job, 0)
    if pending:
        shift_play.start(party, *pending)
        sheet["shift_play"] = party.state["shift_play"]
        sheet.setdefault("shift_asked", {}).update(party.state["shift_asked"])
