"""Shared campaign clock, daily events, medical care and civic actions."""

from datetime import date, timedelta
from types import SimpleNamespace

from . import (
    addiction,
    agenda,
    bank,
    chronicle,
    circles,
    daily,
    dates,
    deadlines,
    effects,
    hospital,
    illness,
    knowledge,
    law,
    life,
    contact_looks,
    meetings,
    npc_activity,
    npc_dialogue,
    npc_mood,
    npc_projects,
    promises,
    routines,
    scene_runtime,
    school_board,
    social,
    visits,
    weather,
)

ACTIONS = (
    *knowledge.ACTIONS,
    *circles.ACTIONS,
    "rumor_local",
    "company",
    "visit",
    "education",
    "date",
    "deadline",
    "event",
    "cancel_event",
    *bank.OPERATIONS,
    "illness",
    "injury",
    "hospital",
    "admit",
    "court",
    "habit",
    "relapse",
)


class Simulation:
    @property
    def actor(self):
        return SimpleNamespace(name=self.state["name"], money=self.state["coins"])

    @property
    def key(self):
        return self.state.get("seed", self.state["world"])

    def era(self):
        era = self.state.get("era", "").casefold()
        return {
            "fantasy": "фэнтези",
            "奇幻": "фэнтези",
            "ファンタジー": "фэнтези",
            "old": "старина",
            "古代": "старина",
            "昔": "старина",
            "future": "будущее",
            "未来": "будущее",
        }.get(era, era if era in hospital.PLACE else "современность")

    def calendar(self):
        data = self.world().get(dates.KEY)
        if data:
            return dates.Calendar(
                data["старт"],
                data["год"],
                data.get("вид", dates.GREG),
                data.get("эра", ""),
            )
        return dates.Calendar(1 + weather._seed(self, "calendar") % 365, 2026)

    def bill(self, amount, purpose):
        return bank.spend(self, amount, purpose, mandatory=True)

    def log(self, note, name):
        return chronicle.add(self, note, source=name)


def snapshot(party):
    s = party.state
    day = party.day
    name = s["name"]
    return {
        **life.view(s),
        "birthdays": social.birthday_rows(s) if daily.enabled(s, "calendar") else {},
        "promises": social.items(party.world()) if daily.enabled(s, "favors") else [],
        **knowledge.snapshot(s),
        **npc_dialogue.snapshot(party),
        "meetings": meetings.snapshot(s),
        **contact_looks.context(s),
        "emotions": npc_mood.nearby(party),
        **circles.snapshot(s),
        "company": scene_runtime.company(s),
        "visits": visits.snapshot(party),
        "nearby": [n.name for n in party.near_npcs()],
        "absent": s.get("absent", {}),
        "last_seen": {
            who: {"place": mark[0], "ago": mark[1]} for who in s.get("seen", {})
            if (mark := party.where_seen(who)) and not scene_runtime.present(s, who)
        },
        **promises.snapshot(party),
        "rumors": s.get("rumors", []) if daily.enabled(s, "reputation") else [],
        "reputation": s["reputation"],
        "crises": s.get("crises", []),
        "routines": routines.info(party),
        "date": party.calendar().text(day),
        "minutes": party.total(),
        "agenda": [agenda.label(party, row) for row in s.get("appointments", [])],
        "season": weather.season_for_day(party, day),
        "weather": weather.weather_of(party, day),
        "holiday": weather.holiday_near(party, day),
        "deadlines": deadlines.visible(party),
        "account": bank.balance(party, name),
        "debt": s.get("debt", 0),
        "ward": s.get("ward"),
        "disease": illness.state(party, name),
        "law": law.state(party, name),
        "dependence": addiction.state(party, party.actor),
    }


def number(raw, low, high):
    if not raw.isascii() or not raw.isdigit() or not low <= int(raw) <= high:
        raise ValueError("invalid range")
    return int(raw)


def elapsed(verb, arg, *, start=0, freeplay=True, player_text=""):
    from . import pace

    if verb == "education":
        return {"practicum": 60, "assessment": 30}.get(arg.partition(" ")[0], 0)
    if verb in (
        *knowledge.ACTIONS,
        *circles.ACTIONS,
        "seed", "hush",
        "company",
        "visit",
        *promises.ACTIONS,
        "plan",
        "event",
        "cancel_event",
        "deadline",
        "date",
        "scene",
        "clue",
        "quest",
        "faction",
        "conflict",
        "schedule",
        "birthday",
        "store",
        "retrieve",
        "shop",
        "purchase",
        "jobhunt",
        "exchange",
    ):
        return 0
    if verb == "rest" and arg == "natural":
        return pace.natural_sleep(start)
    if verb in ("rest", "wait") and arg:
        if ":" in arg:
            return pace.until(arg, start)
        if arg.endswith("m"):
            return number(arg[:-1], 1, pace.DAY)
        return number(arg, 1, 24) * 60
    fixed = {"wait": 60, "rest": 360, "hospital": 360, "serve": 780, "work": 60}
    if verb in fixed:
        return fixed[verb]
    if not freeplay:
        return 0
    if verb == "consume":
        return 6
    fallback = pace.COSTS.get(verb, 15)
    return pace.estimate(player_text, fallback) if player_text else fallback


def perform(party, verb, arg, lines):
    s = party.state
    if verb == "visit":
        return visits.perform(party, arg, lines["visits"])
    if verb == "company":
        return scene_runtime.set_company(s, arg, lines["company"])
    if verb in circles.ACTIONS:
        return circles.perform(party, verb, arg, lines["circles"])
    if verb in knowledge.ACTIONS:
        return knowledge.perform(party, verb, arg, lines["knowledge"])
    first, _, second = arg.partition("|")
    if verb == "education":
        return school_board.perform(party, arg, lines["education"])
    if verb == "date":
        try:
            start = date.fromisoformat(arg) - timedelta(days=party.day - 1)
        except OverflowError as error:
            raise ValueError("invalid date") from error
        s.pop("work_week_start", None)
        dates.set_in(
            party.world(), {"старт": start.timetuple().tm_yday, "год": start.year}
        )
        from .daily import routines as refresh

        refresh(s, party.total())
        return party.calendar().text(party.day)
    if verb in (
        "event",
        "cancel_event",
        "store",
        "retrieve",
        "shop",
        "purchase",
        "jobhunt",
    ):
        return agenda.change(party, verb, arg)
    if verb == "deadline":
        if (
            not second.strip()
            or len(second) > 80
            or len(deadlines.items(party.world())) >= 15
        ):
            raise ValueError("invalid timer")
        deadlines.add(party, second.strip(), number(first, 30, 525600))
        return second.strip()
    if verb in bank.OPERATIONS:
        return bank.move(party, verb, arg)
    if verb == "court":
        return law.sentence(party, arg, lines["justice"])
    if verb == "admit":
        return hospital.treat(party, lines, number(arg, 1, 30))
    if verb == "hospital" and not arg:
        return hospital.treat(party, lines)
    if verb in ("injury", "illness") and first.strip() and len(first) <= 60:
        severity = number(second, 1, 3)
        if verb == "injury":
            s.setdefault("injuries", []).append(
                hospital.injury(first.strip(), severity, party.total(), turn=s["turn"])
            )
            s["wounds"].append(s["turn"])
            s["hp"] -= 2 * severity
            s["bleed"] = max(s["bleed"], severity - 1)
            return first.strip()
        notes = illness.catch(
            party, s["name"], first, severity, labels=lines["panel"]["health"]
        )
        if notes:
            return " · ".join(notes)
    if arg in addiction.HABITS:
        if verb == "habit":
            return str(addiction.use(party, party.actor, arg))
        if verb == "relapse":
            return addiction.relapse(party, party.actor, arg)
    raise ValueError("invalid action")


def tick(party, old, lines):
    new = party.total()
    notes = agenda.tick(party, old, new)
    npc_dialogue.tick(party)
    notes.extend(npc_mood.tick(party, lines["knowledge"]))
    notes.extend(knowledge.tick(party, old, lines["knowledge"]))
    notes.extend(promises.tick(party, old, new, lines))
    notes.extend(routines.tick(party, old, new))
    npc_activity.tick(party)
    notes.extend(npc_projects.tick(party, old, new))
    timers = lines["timers"]
    disabled = party.state.get("disabled", ())
    if "deadlines" not in disabled:
        notes.extend(deadlines.on_time(party, party.actor, old, new, labels=timers))
    members = party.state.get("heroes", {})
    for sheet in (party.state, *members.values()):
        if sheet.get("dead"):
            continue
        effects.advance(sheet, new)
        hero = SimpleNamespace(name=sheet["name"])
        if "illness" not in disabled and not sheet.get("ward"):
            notes.extend(
                illness.on_time(party, hero, old, new, labels=lines["panel"]["health"])
            )
        if "law" not in disabled:
            prefix = hero.name + " · " if members else ""
            notes.extend(
                prefix + note
                for note in law.on_time(party, hero, old, new, labels=timers)
            )
        if "addiction" not in disabled:
            notes.extend(addiction.on_time(party, hero, old, new, labels=timers))
        notes.extend(hospital.tick(party, old, new, lines, patient=sheet))
    return notes
