"""Optional actions for the next appointment and shift on the shared clock."""

from copy import deepcopy
from hashlib import sha256

from . import agenda, career, commute, deadlines, employment, promises, shift_play


def appointment(party, lines):
    if not (item := agenda.upcoming(party)):
        return "", []
    when = commute.when(item["at"])
    title = " · ".join(filter(None, (when, item["what"], item["place"])))
    if agenda.here(party, item):
        label = lines["datebook"]["wait_until"].format(time=when)
        delay = item["at"] - party.total()
        return title, [(label, f"wait {delay}m")]
    return title, commute.routes(party, item["place"], item["at"], lines)


def next_job(party):
    s = party.state
    now = party.total()
    upcoming = []
    for index, job in enumerate(employment.contracts(s), 1):
        span = commute.window(party, job)
        if not span:
            continue
        start, end = span
        if start > now + agenda.NOTICE or (start <= now and commute.here(party, job)):
            continue
        if s.get("shift_asked", {}).get(employment.identity(job)) == end:
            continue
        upcoming.append((max(start, now), index, start, job, end))
    return min(upcoming, default=None)


def work_outfit(s, lines):
    from . import wardrobe

    for name, items in s.get("outfits", {}).items():
        if name.casefold() not in lines["_work_outfits"] or not items:
            continue
        if set(items) == set(wardrobe.clothes(s, s)):
            return None
        preview = deepcopy(s)
        try:
            wardrobe.apply(preview, preview, "wear", name, lines["wardrobe"])
        except ValueError:
            continue
        return name
    return None


def choices(party, lines, actions, *, narrating=False):
    s = party.state
    if (
        "travel" not in actions
        or "wait" not in actions
        or s.get("initiative")
        or (s.get("pending_scene") and not narrating)
        or s.get("scene_retry")
        or s.get("study_card") == [s["turn"], s["name"]]
        or s.get("vacancies") == s["turn"]
        or shift_play.current(party)
    ):
        return None, ()
    title, rows = appointment(party, lines)
    headings = [title] if rows else []
    due, notice = deadlines.notice(party, lines)
    if due is not None:
        when = commute.when(due)
        headings.append(when + " · " + notice)
        move = (lines["datebook"]["wait_until"].format(time=when), f"wait {due - party.total()}m")
        if move not in rows:
            rows.append(move)
    for row in promises.scheduled(party):
        delay = row["до"] - party.total()
        if 0 < delay <= deadlines.NOTICE:
            when = commute.when(row["до"])
            label = lines["word_due"] + " · " + promises.title(row)
            headings.append(when + " · " + lines["datebook"]["soon"].format(minutes=delay, event=label))
            move = (lines["datebook"]["wait_until"].format(time=when), f"wait {delay}m")
            if move not in rows:
                rows.append(move)
            break
    if "shift" in actions and career.enabled(s) and (match := next_job(party)):
        _, index, start, job, end = match
        labels = lines["datebook"]
        here = commute.here(party, job)
        if here or commute.trips(party, job, end, lines):
            status = labels["late" if start < party.total() else "shift"]
            headings.append(
                " · ".join(
                    filter(
                        None, (status, commute.when(start), job["name"], job["site"])
                    )
                )
            )
            caption = labels["at_work" if here else "to_work"]
            rows.append((caption, f"shift commute {index}"))
            if outfit := work_outfit(s, lines):
                rows.append(
                    (labels["dress"].format(outfit=outfit), f"shift dress {index}")
                )
    if not rows:
        return None, ()
    question = s["name"] + " · " + "\n".join(headings)
    identity = (s["created_at"], s["turn"], question, rows)
    return {
        "kind": "calendar",
        "tag": "calendar-" + sha256(repr(identity).encode()).hexdigest()[:24],
        "герой": s["name"],
        "вопрос": question,
        "варианты": [{"label": label, "available": True} for label, _ in rows],
    }, tuple(move for _, move in rows)


def command(party, data, lines, actions):
    card, moves = choices(party, lines, actions)
    i = data.get("index")
    if (
        not card
        or card["герой"] != data.get("hero")
        or card["tag"] != data.get("tag")
        or type(i) is not int
        or not 0 <= i < len(moves)
    ):
        raise ValueError("stale calendar action")
    return moves[i]


def dress(party, arg, lines, actions):
    from . import wardrobe

    s = party.state
    match = next_job(party)
    if (
        not match
        or arg != f"dress {match[1]}"
        or "shift" not in actions
        or shift_play.current(party)
        or not (outfit := work_outfit(s, lines))
    ):
        raise ValueError("no work outfit available")
    wardrobe.apply(s, s, "wear", outfit, lines["wardrobe"])
    return "commute " + arg.removeprefix("dress ")
