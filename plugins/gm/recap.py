"""Reconstruct a return to a saved campaign from the local turn clock."""

import time

from ely.core.scope import current_scope

from . import actors, chronicle, craft, effects
from .campaigns import Party
from .rewind import read_point

BREAK = 3 * 60 * 60


def _clip(value, size):
    text = " ".join(value.split())
    return text if len(text) <= size else text[: size - 1].rstrip() + "…"


def summarize(game, state, actor=""):
    if state.get("ended") or state.get("awaiting_hero"):
        return []
    state = dict(state, heroes=dict(state.get("heroes", {})))
    actors.select(state, actor or actors.active(state))
    party = Party(state)
    labels = game.lines["recap"]
    guide = craft.guide(state, game.game_labels["craft"])
    title = state.get("title") or state["world"]
    rows = [labels["title"].format(title=_clip(title, 80))]
    events = []
    for item in chronicle.items(party):
        if item.get("видимость") == "тайно" or item.get("тип") == "gm_note":
            continue
        entry = str(item.get("текст") or "").strip()
        if (
            entry
            and not entry.startswith(("{", "[", *game.condition_prefixes))
            and (not events or events[-1] != entry)
        ):
            events.append(entry)
    rows.extend("• " + _clip(entry, 125) for entry in events[-5:])
    clock = party.total()
    now = [
        state["name"],
        party.calendar().text(party.day),
        f"{clock // 60 % 24:02}:{clock % 60:02}",
        state["location"],
    ]
    rows.append(" · ".join(_clip(part, 45) for part in now if part))
    if names := [npc.name for npc in party.near_npcs()]:
        rows.append(labels["near"] + " · " + _clip(", ".join(names), 100))
    goal = guide.get("scene_goal") or guide.get("task") or state.get("objective")
    if goal:
        rows.append(labels["goal"] + " · " + _clip(goal, 135))
    if active := list(effects.lines(state, clock, game.lines["effects"])):
        rows.append(_clip(" · ".join(active), 150))
    return rows


def visible(game, key, state, actor=""):
    if state.get("mode") != "open":
        return {}
    seen = game.db.execute(
        "SELECT ts FROM gm_activity WHERE scope=? AND campaign=? ORDER BY revision DESC LIMIT 1",
        (current_scope(), key),
    ).fetchone()
    if seen and seen[0] > 0 and time.time() - seen[0] >= BREAK:
        if rows := summarize(game, state, actor):
            return {"recap": rows}
    return {}


def before_move(game, key, turn, actor, *, snapshot=None):
    """Retry the same transition after a restart without copying prose into saves."""
    # Undo gives the snapshot a fresh revision but preserves the move's journal ID
    # and timestamp. Measure the gap against the move immediately preceding it.
    source, state = snapshot if snapshot is not None else game._read_snapshot(key)
    if not state or state["turn"] != turn or state.get("pending_scene", {}).get("turn") != turn:
        return []
    last = state["history"][-1] if state["history"] else {}
    row = game.db.execute(
        """SELECT CAST(s.world AS BLOB) FROM gm_campaign c
           JOIN gm_snapshots s USING(scope,campaign,revision)
           JOIN gm_activity a ON a.scope=c.scope AND a.campaign=c.campaign
             AND a.revision=?
           WHERE c.scope=? AND c.campaign=? AND c.revision=? AND c.world=?
             AND a.ts - (SELECT NULLIF(p.ts,0) FROM gm_activity p
                  WHERE p.scope=c.scope AND p.campaign=c.campaign AND p.revision<a.revision
                  ORDER BY p.revision DESC LIMIT 1)>=?""",
        (last.get("turn", turn), current_scope(), key, turn, source, BREAK),
    ).fetchone()
    if not row:
        return []
    prior = read_point(row[0], state)
    return summarize(game, prior, actor) if prior else []
