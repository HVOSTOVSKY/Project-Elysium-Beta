"""Story contract shared by the player, master, narrator and saved campaigns."""

from . import scene_runtime


def restore(s):
    free = s.setdefault("freeplay", True)
    s.setdefault("map_free", free)
    s.setdefault("objective", "" if free else s["premise"])


def configure(s, free, objective=""):
    from .campaigns import checked, public

    if type(free) is not bool:
        raise ValueError("invalid story mode")
    goal = public(checked(objective, 1600))
    if free and goal:
        raise ValueError("unexpected objective")
    if free:
        if s.get("objective"):
            s["paused_objective"] = s["objective"]
        s["objective"] = ""
    else:
        s["objective"] = (
            goal or s.get("objective") or s.get("paused_objective") or s["premise"]
        )
        s.pop("paused_objective", None)
    s["freeplay"] = free


def line(s, lines):
    if s["ended"]:
        return f"{lines['move_finish']} {s['ended']}"
    if s["freeplay"]:
        return lines["story_labels"]["free"]
    return f"{lines['story_labels']['objective']} · {s['objective']}"


def instruction(s):
    if s.get("ended"):
        return "Give an epilogue grounded in the recorded outcome. Do not reopen the story or ask for another move."
    if s.get("freeplay", True):
        return (
            "This is an open world without a final goal. A quiet turn is valid. "
            "Use the existing place, clock, local people, routines and consequences. "
            "Never invent deadlines, strangers, mysteries or threats to force a plot. Leave the next move open."
        )
    return (
        "This story has a victory condition in objective. State it plainly in the opening scene. "
        "Show the consequences of the last action and give the player a meaningful next choice. "
        "Never change the objective, claim victory or end the campaign on your own."
    )


def close(party, outcome, lines):
    from .campaigns import checked, public

    outcome = public(checked(outcome, 590))
    if not outcome or "|" in outcome:
        raise ValueError("invalid outcome")
    if scene_runtime.data(party).get("статус") == "активен":
        if not scene_runtime.record(party, "закрыть|" + outcome):
            raise ValueError("invalid scene")
    party.state["ended"] = outcome
    party.state["last"] = line(party.state, lines)
