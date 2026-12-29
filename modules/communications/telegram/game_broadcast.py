"""Simulated audience, gear shop and confirmation against a specific broadcast."""

import json

from .game_sheet import _literal, panel_error

ACTIONS = {
    "show_menu",
    "show_gear",
    "show_log",
    "show_pick",
    "show_apply",
    "show_cancel",
}


def render(menu, gm, key, actor, revision, action, move, message):
    labels = menu.labels
    created, selection = move

    def button(kind, title, value=""):
        return (*menu.button(kind, key, [created, value], revision, title), actor)

    try:
        with gm.db.transaction("telegram.broadcast"):
            state = json.loads(gm.actor_state(key, actor))
            book = state.get("broadcast")
            if (
                not actor
                or not book
                or state.get("name") != actor
                or state.get("revision") != revision
                or state.get("created_at") != created
                or message is not None
            ):
                raise LookupError
            if action in {"show_cancel", "show_apply"} and not menu.consume():
                raise LookupError
            heading = _literal(actor) + " · " + book["title"]
            offers = book["offers"]
            if action == "show_log":
                menu.row(button("show_menu", book["title"]))
                return heading + "\n" + "\n".join(book["history"])
            if action in {"show_menu", "show_gear", "show_cancel"}:
                gear = action == "show_gear"
                lines = [heading, book["summary"]]
                for name, offer in offers.items():
                    if (name in book["slots"]) != gear:
                        continue
                    if offer["ready"]:
                        menu.row(button("show_pick", offer["label"], name))
                    else:
                        lines.append(offer["detail"])
                if gear:
                    menu.row(button("show_menu", book["title"]))
                else:
                    if any(k in offers for k in book["slots"]):
                        menu.row(button("show_gear", book["gear"]))
                    if book["history"]:
                        menu.row(button("show_log", book["log"]))
                menu.row(menu.button("refresh", key))
                return "\n".join(lines)
            offer = offers.get(selection)
            if not offer or not offer["ready"]:
                raise LookupError
            if action == "show_pick":
                menu.row(
                    button("show_apply", book["confirm"], selection),
                    button("show_cancel", labels["sheet_cancel"]),
                )
                return "\n".join([heading, offer["detail"]])
            reply = json.loads(
                gm._resolve_turn(
                    key, offer["command"], revision, hero=actor, narrate=False
                )
            )
            if "error" in reply:
                raise ValueError(reply["error"])
    except (ValueError, LookupError) as error:
        menu.row(menu.button("refresh", key))
        return panel_error(labels, error)
    menu.row(
        (
            *menu.button(
                "show_menu", key, [created, ""], reply["revision"], book["title"]
            ),
            actor,
        ),
        menu.button("refresh", key),
    )
    return _literal(reply["last"])
