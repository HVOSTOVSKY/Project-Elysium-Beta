"""Project the selected character onto a shared world for one action or view."""

from . import rules


def remember_names(actor, names):
    """Preserve the spelling and order of earlier names without duplicating the current one."""
    seen = {actor["name"].casefold()}
    previous = []
    for alias in names:
        key = alias.casefold()
        if key and key not in seen:
            previous.append(alias)
            seen.add(key)
    actor["former_names"] = previous
    actor["aka"] = ", ".join(previous)


PERSONAL = frozenset(
    [
        "name",
        "role",
        "player",
        "hero",
        "hp",
        "max_hp",
        "mana",
        "mana_max",
        "mana_minutes",
        "last_cast",
        "fitness",
        "spells",
        "traits",
        "levels",
        "backstory",
        "look",
        "conditions",
        "bag",
        "memberships",
        "coins",
        "gear",
        "outfits",
        "from_closet",
        "alarm",
        "work_alarm_off",
        "dirty",
        "stash",
        "damage_by_item",
        "bleed",
        "bleed_minutes",
        "hunger",
        "exhaustion",
        "wounds",
        "crises",
        "crisis_log",
        "crisis_choices",
        "injuries",
        "trauma",
        "illness",
        "dependence",
        "intoxication",
        "heat",
        "custody",
        "reputation",
        "level",
        "xp",
        "weapon",
        "needs",
        "need_remainders",
        "starvation_minutes",
        "dead",
        "death_saves",
        "scales",
        "_diary",
        "hobby",
        "pet",
        "kinship",
        "family_name",
        "papers",
        "declined_kin",
        "_family_notes",
        "last_game",
        "habits",
        "habit_progress",
        "habit_context",
        "declined_training",
        "languages",
        "learning",
        "race",
        "form",
        "form_base",
        "transition",
        "previous_race",
        "birthday",
        "payments",
        "purchases",
        "inbox",
        "outbox",
        "mail_goals",
        "device_lost",
        "status",
        "revived_by",
        "debt",
        "loan",
        "job",
        "other_jobs",
        "education",
        "academy",
        "diplomas",
        "career",
        "career_history",
        "qualifications",
        "work_window",
        "work_practice",
        "incomes",
        "seniority",
        "missed_shifts",
        "shift_ends",
        "shift_play",
        "shift_asked",
        "ward",
        "body",
        "marks",
        "art",
        "fame",
        "channel",
        "home",
        "identity",
        "features",
        "signs",
        "relations",
        "pose",
        "known_by",
        "_seen_looks",
        "face_minutes",
        "smudged",
        "polish_minutes",
        "chipped",
        "cosmetics",
        "cosmetics_locked",
        "nail_style",
        "nail_style_locked",
        "makeup",
        "makeup_locked",
        "nails",
        "nails_locked",
        "aka",
        "former_names",
        "sex",
        "scars",
        "injuries_log",
    ]
)


def select(state, who):
    if not isinstance(who, str):
        raise ValueError("invalid hero")
    if not who or who == state["name"]:
        return
    if state.get("mode") != "open" or who not in state.get("heroes", {}):
        raise ValueError("unknown hero")
    incoming = state["heroes"].pop(who)
    fields = PERSONAL - {"debt", "loan"} if state.get("shared_debt") else PERSONAL
    outgoing = {k: state.pop(k) for k in fields if k in state}
    state["heroes"][outgoing["name"]] = outgoing
    defaults = rules.start(who, "scout")
    for field in fields:
        if field in defaults:
            state[field] = defaults[field]
    state.update(hero=who, bag={}, coins=0)
    state.update({k: v for k, v in incoming.items() if k in fields})


def active(state):
    """Use the next living hero, including the target of an enemy's turn."""
    order = state.get("initiative", ())
    heroes = state.get("heroes", {})
    for name in order:
        if name == state["name"] or name in heroes:
            return name
    if state["hp"] <= 0:
        for name, member in heroes.items():
            if member["hp"] > 0:
                return name
        if state.get("dead"):
            for name, member in heroes.items():
                if not member.get("dead"):
                    return name
    return state["name"]
