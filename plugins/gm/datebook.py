"""Build the shared calendar around one hero without modifying their campaign."""

from . import agenda, career, dates, deadlines, employment, promises, visits, weather
from .timetable import DAY


def next_shift(party):
    hero = party.state
    if not career.enabled(hero) or hero.get("dead") or hero.get("ended"):
        return None
    best = None
    for job, span in employment.scheduled(hero):
        at = next(employment.starts(party, hero, job, span, days=14), None)
        if at is not None and (best is None or at < best[0]):
            best = at, job
    return best


def project(party, birthdays, lines):
    labels = lines["datebook"]
    now = party.total()
    cal = party.calendar()

    def stamp(day):
        if cal.kind == dates.GREG:
            return cal.text(day)
        d, m, y = cal.date(day)
        return f"{d:02}.{m:02}.{y} {cal.era}".strip()

    rows = []
    alert = ""
    for item in party.state.get("appointments", []):
        at = item["at"]
        if at <= now:
            continue
        rows.append((at, agenda.label(party, item)))
        if not alert and at - now <= agenda.NOTICE:
            alert = labels["soon"].format(minutes=at - now, event=item["what"])
            if item["place"]:
                alert += " · " + item["place"]

    next_event = None
    if rows:
        at, title = min(rows, key=lambda row: row[0])
        next_event = {"at": at, "label": title}

    if "deadlines" not in party.state.get("disabled", ()):
        for timer in deadlines.visible(party):
            at = timer["до"]
            label = lines["move_deadline"] + " · " + timer["что"]
            title = f"{stamp(at // DAY + 1)} · {at // 60 % 24:02}:{at % 60:02} · {label}"
            rows.append((at, title))
            if not next_event or at < next_event["at"]:
                next_event = {"at": at, "label": title}
                if at - now <= deadlines.NOTICE:
                    alert = labels["soon"].format(minutes=at - now, event=label)

    for promise in promises.scheduled(party):
        at = promise["до"]
        if at <= now:
            continue
        label = lines["word_due"] + " · " + promises.title(promise)
        title = f"{stamp(at // DAY + 1)} · {at // 60 % 24:02}:{at % 60:02} · {label}"
        rows.append((at, title))
        if not next_event or at < next_event["at"]:
            next_event = {"at": at, "label": title}
            if at - now <= deadlines.NOTICE:
                alert = labels["soon"].format(minutes=at - now, event=label)

    for visit in visits.snapshot(party):
        at = visit["end"]
        label = lines["visits"]["due"].format(name=visit["name"])
        title = f"{stamp(at // DAY + 1)} · {at // 60 % 24:02}:{at % 60:02} · {label}"
        rows.append((at, title))
        if not next_event or at < next_event["at"]:
            next_event = {"at": at, "label": title}
            if at - now <= deadlines.NOTICE:
                alert = labels["soon"].format(minutes=at - now, event=label)

    if shift := next_shift(party):
        at, job = shift
        title = f"{stamp(at // DAY + 1)} · {at // 60 % 24:02}:{at % 60:02} · {labels['shift']} · {job['name']}"
        if job.get("site"):
            title += " · " + job["site"]
        rows.append((at, title))

    era = party.era()
    holidays = weather.holidays(era)
    names = labels["old" if era in (weather.FANTASY, weather.OLDEN) else "modern"]
    festivals = {entry[0]: title for entry, title in zip(holidays, names, strict=True)}
    by_date = {}
    for name, value in birthdays.items():
        by_date.setdefault(value, []).append(name)
    for offset in range(15):
        day = party.day + offset
        day_start = (day - 1) * DAY
        d, m, _ = cal.date(day)
        festival = festivals.get(cal.day_of_year(day))
        if festival:
            rows.append((day_start, f"{stamp(day)} · ✦ {festival}"))
        for name in by_date.get(f"{d:02}.{m:02}", ()):
            rows.append(
                (day_start, f"{stamp(day)} · {lines['move_birthday']} · {name}")
            )
    result = {
        "title": labels["title"],
        "later_title": labels["later"],
        "distant_title": labels["distant"],
        "week": [],
        "later": [],
        "distant": [],
        "alert": alert,
        "upcoming": [],
        "next_event": next_event,
        "timer_notice": deadlines.notice(party, lines)[1],
    }
    for at, title in sorted(rows):
        delay = at - now
        period = (
            "week" if delay <= 7 * DAY else "later" if delay <= 14 * DAY else "distant"
        )
        result[period].append(title)
        if delay <= 2 * DAY and len(result["upcoming"]) < 4:
            result["upcoming"].append(title)
    return result
