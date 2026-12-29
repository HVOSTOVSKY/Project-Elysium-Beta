"""Derive work alarms from scheduled shifts and honor each hero's manual clock."""

from . import career, employment, pace
from .timetable import DAY


def next_wake(party, hero):
    if (
        hero.get("alarm")
        or hero.get("work_alarm_off")
        or hero.get("dead")
        or party.state.get("ended")
        or not career.enabled(party.state)
    ):
        return None
    now = party.total()
    best = None
    for job, span in employment.scheduled(hero):
        before = span.start - 300 if 300 < span.start < 360 else 60
        for start in employment.starts(party, hero, job, span, days=7):
            at = start - before
            if at <= now:
                continue
            if best is None or at < best["at"]:
                best = {
                    "job": job["name"],
                    "at": at,
                    "time": f"{at // 60 % 24:02}:{at % 60:02}",
                }
            break
    return best


def controls(party, labels):
    hero = party.state
    if hero.get("alarm") or not career.enabled(hero) or not any(employment.scheduled(hero)):
        return None
    kind = "wake_on" if hero.get("work_alarm_off") else "wake_off"
    wake = next_wake(party, hero)
    title = labels["shift_alarm"]
    if wake:
        day = wake["at"] // DAY + 1
        title = labels["wake_due"].format(day=day, time=wake["time"], job=wake["job"])
    return (kind, title, {}, f"jobhunt {kind}")


def pending(party):
    """Capture the schedule before a gig can be settled or removed by the turn."""
    state = party.state
    now = party.total()
    for hero in (state, *state.get("heroes", {}).values()):
        if alarm := hero.get("alarm"):
            yield pace.until(alarm, now), hero, alarm
        elif wake := next_wake(party, hero):
            yield wake["at"] - now, hero, wake["time"] + " · " + wake["job"]


def ring(queue, minutes, group):
    for delta, hero, caption in sorted(queue, key=lambda row: row[0]):
        if delta <= minutes:
            who = hero["name"] + " · " if group else ""
            if caption == hero.get("alarm"):
                hero.pop("alarm")
            yield "⏰ " + who + caption
