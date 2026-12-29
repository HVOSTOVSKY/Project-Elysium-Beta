"""Review and confirm a fictional post or guest invitation at the current table."""

import json

from .game_sheet import _literal, panel_error

ACTIONS = {"feed_press", "feed_menu", "feed_write", "feed_confirm", "feed_cancel"}


def render(menu, gm, key, actor, revision, action, move, message):
    labels = menu.labels
    created, selection, caption = move

    def button(kind, title, choice="", body=""):
        return (
            *menu.button(kind, key, [created, choice, body], revision, title),
            actor,
        )

    try:
        with gm.db.transaction("telegram.feed"):
            state = json.loads(gm.actor_state(key, actor))
            book = state.get("social")
            if (
                not actor
                or not book
                or state.get("name") != actor
                or state.get("revision") != revision
                or state.get("created_at") != created
                or (message is not None and action != "feed_write")
            ):
                raise LookupError
            if action in {"feed_confirm", "feed_cancel"} and not menu.consume():
                raise LookupError
            title = _literal(actor) + " · " + book["title"]
            if action == "feed_press":
                menu.row(button("feed_menu", book["title"]))
                return "\n\n".join([book["press"], *map(_literal, book["articles"])])
            if action in {"feed_menu", "feed_cancel"}:
                for kind, item in book["offers"].items():
                    menu.row(button("feed_write", item["label"], kind))
                if book["articles"]:
                    menu.row(button("feed_press", book["press"]))
                menu.row(menu.button("refresh", key))
                return "\n".join(
                    [title, _literal(book["summary"]), *map(_literal, book["feed"])]
                )
            item = book["offers"].get(selection)
            if not item:
                raise LookupError
            if action == "feed_write":
                if message is None and not item.get("instant"):
                    menu.reply_prefix = f"/gm compose {menu.callback}"
                    return "\n".join(
                        [title, item["label"], item["hint"], labels["sheet_reply"]]
                    )
                if item.get("instant"):
                    if message is not None:
                        raise ValueError
                    caption = ""
                else:
                    caption = message.strip()
                    if not caption.isprintable() or not 1 <= len(caption) <= 80:
                        raise ValueError
                menu.row(
                    button("feed_confirm", book["confirm"], selection, caption),
                    button("feed_cancel", labels["sheet_cancel"]),
                )
                return "\n".join(
                    [title, item["label"], _literal(item.get("detail", caption))]
                )
            reply = json.loads(
                gm._resolve_turn(
                    key,
                    item["command"] + "|" + caption,
                    revision,
                    hero=actor,
                    narrate=False,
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
                "feed_menu", key, [created, "", ""], reply["revision"], book["title"]
            ),
            actor,
        ),
        menu.button("refresh", key),
    )
    return _literal(reply["last"])
