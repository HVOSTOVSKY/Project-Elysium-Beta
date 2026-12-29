"""Review a hero's legal record and confirm one decision against the same case."""

import json
import re

from .game_sheet import panel_error

ACTIONS = {"justice", "trial_select", "trial_apply", "trial_cancel"}


def render(menu, gm, key, actor, revision, action, move, message):
    t = menu.labels
    created, selection = move
    if not actor or (message is not None and (action != "trial_select" or selection != "bribe")):
        return t["stale"]

    def button(kind, title, value=""):
        return (*menu.button(kind, key, [created, value], revision, title), actor)

    try:
        with gm.db.transaction("telegram.court"):
            state = json.loads(gm.actor_state(key, actor))
            if (state.get("created_at") != created or state.get("revision") != revision
                    or state.get("name") != actor or state.get("mode") != "open"
                    or "court" not in state["actions"]):
                raise LookupError
            card = state["justice"]
            if (action in {"trial_apply", "trial_cancel"} or message is not None) and not menu.consume():
                raise LookupError
            if action in {"justice", "trial_cancel"}:
                for value, offer in card["choices"].items():
                    menu.row(button("trial_select", offer["label"], value))
                menu.row(menu.button("refresh", key))
                return actor + "\n" + card["summary"]
            choice = selection.partition("|")[0]
            offer = card["choices"].get(choice)
            if not offer:
                raise LookupError
            if action == "trial_select":
                text = actor + " · " + offer["label"] + "\n" + offer["detail"]
                if choice == "bribe":
                    if message is None:
                        menu.reply_prefix = f"/gm compose {menu.callback}"
                        return text + "\n" + card["amount"] + "\n" + t["sheet_reply"]
                    amount = message.strip()
                    if not re.fullmatch(r"[1-9][0-9]{0,8}", amount) or int(amount) > card["balance"]:
                        raise ValueError
                    selection += "|" + amount
                    text += "\n" + card["amount"] + " · " + amount
                menu.row(button("trial_apply", card["confirm"], selection), button("trial_cancel", t["sheet_cancel"]))
                return text
            reply = json.loads(gm._resolve_turn(key, "court " + selection, revision, hero=actor, narrate=False))
            if "error" in reply:
                raise ValueError(reply["error"])
    except (LookupError, ValueError) as error:
        menu.row(menu.button("refresh", key))
        return panel_error(t, error)
    menu.row(menu.button("refresh", key), menu.button("parties"))
    return reply["last"]
