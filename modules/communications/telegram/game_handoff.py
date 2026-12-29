"""Review a carried item and its recipient before changing a party inventory."""

import json

from .game_sheet import _literal, panel_error

ACTIONS = {"give_pick", "give_review", "give_confirm", "give_cancel"}


def render(menu, gm, key, actor, revision, action, move, message):
    labels = menu.labels
    created, item, selection = move

    def button(kind, label, value=""):
        return (*menu.button(kind, key, [created, item, value], revision, label), actor)

    try:
        with gm.db.transaction("telegram.handoff"):
            state = json.loads(gm.actor_state(key, actor))
            book = state.get("handoff")
            if (
                message is not None
                or not actor
                or state.get("name") != actor
                or not book
                or state["revision"] != revision
                or state["created_at"] != created
                or not state["bag"].get(item)
            ):
                raise LookupError
            if action in {"give_confirm", "give_cancel"} and not menu.consume():
                raise LookupError
            title = _literal(actor) + " · " + book["title"]
            label = _literal(gm.lines["panel"]["goods"].get(item, item)) + " × 1"
            targets = book["recipients"]
            if action in {"give_pick", "give_cancel"}:
                index = selection if action == "give_pick" else 0
                for row in targets[index : index + 8]:
                    menu.row(button("give_review", row["name"], row["token"]))
                if index:
                    menu.row(button("give_pick", labels["btn_back"], index - 8))
                if index + 8 < len(targets):
                    menu.row(button("give_pick", labels["btn_more"], index + 8))
                menu.row(
                    (
                        *menu.button(
                            "inventory", key, 0, revision, labels["btn_inventory"]
                        ),
                        actor,
                    )
                )
                return title + "\n" + label
            command = gm.panel_command(
                key,
                "handoff_move",
                {
                    "hero": actor,
                    "revision": revision,
                    "item": item,
                    "target": selection,
                },
            )
            if action == "give_review":
                recipient = next(
                    row["name"] for row in targets if selection == row["token"]
                )
                menu.row(
                    button("give_confirm", book["confirm"], selection),
                    button("give_cancel", labels["sheet_cancel"]),
                )
                return title + "\n" + label + " → " + _literal(recipient)
            reply = json.loads(
                gm._resolve_turn(key, command, revision, hero=actor, narrate=False)
            )
            if "error" in reply:
                raise ValueError(reply["error"])
    except (ValueError, LookupError) as error:
        menu.row(menu.button("refresh", key))
        return panel_error(labels, error)
    menu.row(
        (
            *menu.button(
                "inventory", key, 0, reply["revision"], labels["btn_inventory"]
            ),
            actor,
        )
    )
    return _literal(reply["last"])
