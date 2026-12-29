"""Personal work scenes on the party clock. Payroll stays in employment.settle."""

from hashlib import sha256

from . import agenda, career, commute, employment

STEPS = 3


def current(party):
    s = party.state
    play = s.get("shift_play")
    if not play or play["end"] <= party.total() or not career.enabled(s):
        return None
    for index, job in enumerate(employment.contracts(s), 1):
        if (
            employment.identity(job) == play["job"]
            and (play.get("depart") or commute.here(party, job))
            and (span := commute.window(party, job))
            and span[1] == play["end"]
            and (not play["step"] or span[0] <= party.total())
        ):
            return index, job, play
    return None


def can_answer(s, hero):
    """Narrated replies to a personal shift belong to its participant."""
    if not s.get("heroes") or not s.get("history") or s.get("initiative"):
        return True
    actor = s["history"][-1].get("actor")
    if not actor or actor == hero:
        return True
    owner = s if actor == s["name"] else s["heroes"].get(actor, {})
    return not owner.get("shift_play")


def playing(party):
    match = current(party)
    return bool(match and match[2]["step"])


def start(party, job, step):
    span = commute.window(party, job)
    if not span or (step and (span[0] > party.total() or not commute.here(party, job))):
        raise ValueError("outside shift")
    s = party.state
    end = span[1]
    key = employment.identity(job)
    s["shift_asked"] = {
        k: v for k, v in s.get("shift_asked", {}).items() if v > party.total()
    }
    s["shift_asked"][key] = end
    s["shift_play"] = {"job": key, "end": end, "step": step}
    if not commute.here(party, job):
        s["shift_play"]["depart"] = True


def visit(party, verb):
    s = party.state
    if not career.enabled(s):
        return
    if match := current(party):
        _, job, play = match
        if commute.here(party, job):
            play.pop("depart", None)
            return
        if verb != "travel":
            return
    s.pop("shift_play", None)
    if verb not in ("travel", "wait", "look", "scene", "talk", "meet", "try"):
        return
    for job in employment.contracts(s):
        if not job["site"] or not commute.here(party, job):
            continue
        span = commute.window(party, job)
        if not span or (span[0] > party.total() and verb != "travel"):
            continue
        if span[0] > party.total() and (item := agenda.upcoming(party)):
            if item["at"] <= span[0] and agenda.here(party, item):
                continue
        if s.get("shift_asked", {}).get(employment.identity(job)) != span[1]:
            start(party, job, 0)
        break


def question(s, job, play, labels, *, trip=None):
    step = play["step"]
    end = play["end"]
    times = commute.when(end)
    if not step:
        times = commute.when(end - employment.window(job).length) + "–" + times
    title = f"{job['name']} · {s['name']} · {times}"
    if trip is not None:
        return f"{title} · {job['site']} · {trip}"
    if not step:
        return title + " · " + labels["choose_shift"]
    track = s["career"]["track"] if career.attached(s) is job else career.track(job)
    events = career.events(job, track, labels)
    event = (
        events[(play["end"] // 1440 + step - 1) % len(events)]
        if step < STEPS
        else labels["handover"]
    )
    return f"{title} · {step}/{STEPS} · {event}"


def menu_action(action):
    return action in ("shift cancel", "shift stop") or action.startswith("shift ask ")


def prepare(party, arg, labels):
    s = party.state
    if s.get("pending_scene") or not career.enabled(s):
        raise ValueError("unavailable")
    if arg.startswith("ask "):
        job = employment.selected(s, arg[4:])
        if playing(party) or not commute.here(party, job):
            raise ValueError("shift menu unavailable")
        start(party, job, 0)
        return 0, labels["ask_shift"] + " · " + job["name"]
    if arg.startswith("commute "):
        if playing(party):
            raise ValueError("already playing")
        job = employment.selected(s, arg[8:])
        start(party, job, 0)
        return 0, job["name"]
    if arg.startswith("play "):
        if playing(party):
            raise ValueError("already playing")
        job = employment.selected(s, arg[5:])
        start(party, job, 1)
        return 0, question(s, job, s["shift_play"], labels)
    match = current(party)
    if not match:
        raise ValueError("no shift in progress")
    _, job, play = match
    if not play["step"]:
        if arg == "cancel":
            s.pop("shift_play")
            return 0, labels[
                "dismiss_shift" if commute.here(party, job) else "cancel_trip"
            ]
        delay = play["end"] - employment.window(job).length - party.total()
        if delay <= 0 or not commute.here(party, job):
            raise ValueError("no early arrival")
        if arg == "begin":
            play["step"] = 1
            return delay, question(s, job, play, labels)
        if arg == "skip":
            s.pop("shift_play")
            job["manual_end"] = play["end"]
            return play["end"] - party.total(), job["name"]
        raise ValueError("unknown choice")
    if arg == "stop":
        s.pop("shift_play")
        return 0, labels["stop_shift"]
    if arg != "next":
        raise ValueError("unknown choice")
    left = play["end"] - party.total()
    if play["step"] == STEPS:
        s.pop("shift_play")
        job["manual_end"] = play["end"]
        return left, job["name"]
    delta = left // (STEPS + 1 - play["step"])
    play["step"] += 1
    return delta if delta >= 20 else 0, question(s, job, play, labels)


def choices(party, labels, *, lines=None):
    s = party.state
    if s.get("pending_scene") or s.get("scene_retry") or not (match := current(party)):
        return None, ()
    return _offer(party, match, labels, lines)


def narration(party, lines):
    if not (match := current(party)):
        return None
    _, job, play = match
    card, _ = _offer(party, match, lines["finance"], lines)
    phase = (
        "episode" if play["step"] else "choice" if commute.here(party, job) else "route"
    )
    return {
        "phase": phase,
        "hero": card["герой"],
        "job": job["name"],
        "episode": play["step"],
        "total": STEPS,
        "question": card["вопрос"],
        "buttons": [row["label"] for row in card["варианты"]],
    }


def _offer(party, match, labels, lines):
    s = party.state
    index, job, play = match
    step = play["step"]
    trip = None
    if not commute.here(party, job):
        if lines is None:
            return None, ()
        routes = commute.trips(party, job, play["end"], lines)
        trip = labels["choose_trip" if routes else "no_trip"]
        routes.append((labels["cancel_trip"], "shift cancel"))
        captions, moves = zip(*routes, strict=True)
    elif step:
        captions = (
            labels["finish_shift" if step == STEPS else "next_scene"],
            labels["stop_shift"],
        )
        moves = ("shift next", "shift stop")
    else:
        early = play["end"] - employment.window(job).length > party.total()
        captions = (labels["skip_shift"], labels["play_shift"], labels["dismiss_shift"])
        moves = (
            ("shift skip", "shift begin", "shift cancel")
            if early
            else (f"shift {index}", f"shift play {index}", "shift cancel")
        )
    identity = (
        s["created_at"],
        s["turn"],
        s["name"],
        play["job"],
        play["end"],
        step,
        moves,
    )
    tag = "shift-" + sha256(repr(identity).encode()).hexdigest()[:24]
    return {
        "tag": tag,
        "kind": "shift",
        "герой": s["name"],
        "вопрос": question(s, job, play, labels, trip=trip),
        "варианты": [{"label": caption, "available": True} for caption in captions],
    }, moves


def command(party, data, labels, *, lines=None):
    card, moves = choices(party, labels, lines=lines)
    i = data.get("index")
    if (
        not card
        or card["герой"] != data.get("hero")
        or card["tag"] != data.get("tag")
        or type(i) is not int
        or not 0 <= i < len(moves)
    ):
        raise ValueError("stale shift")
    return moves[i]
