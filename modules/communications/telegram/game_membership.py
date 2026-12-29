"""Paginate factions and confirm a decision against a fresh actor view."""

import json

from .game_sheet import _literal, panel_error

ACTIONS = {
    "guild_menu",
    "guild_presets",
    "guild_group",
    "guild_pick",
    "guild_apply",
    "guild_cancel",
}


def render(menu, gm, key, actor, revision, action, move, message):
    created, selection = move

    def button(kind, title, value=""):
        return (*menu.button(kind, key, [created, value], revision, title), actor)

    try:
        with gm.db.transaction("telegram.guild"):
            state = json.loads(gm.actor_state(key, actor))
            book = state.get("membership")
            if (
                not actor
                or not book
                or state.get("name") != actor
                or state.get("revision") != revision
                or state.get("created_at") != created
                or message is not None
            ):
                raise LookupError
            master = not menu.forum or menu.forum.owner()
            if action in ("guild_apply", "guild_cancel") and not menu.consume():
                raise LookupError
            heading = _literal(actor) + " · " + book["title"]
            back = button("guild_menu", book["title"])
            if action in ("guild_menu", "guild_cancel"):
                start = int(selection or 0) if action == "guild_menu" else 0
                groups = book["groups"]
                for i, row in enumerate(groups[start : start + 7], start):
                    menu.row(button("guild_group", _literal(row["name"]), i))
                if start or start + 7 < len(groups):
                    menu.row(
                        *[
                            button("guild_menu", arrow, pos)
                            for arrow, pos in [("‹", start - 7), ("›", start + 7)]
                            if 0 <= pos < len(groups)
                        ]
                    )
                if master and book["presets"]:
                    menu.row(button("guild_presets", book["spawn"]))
                menu.row(menu.button("refresh", key))
                return heading
            if action == "guild_presets" and master:
                for item in book["presets"]:
                    menu.row(button("guild_pick", item["name"], item["command"]))
                menu.row(back)
                return heading + " · " + book["spawn"]
            if action == "guild_group":
                group = book["groups"][selection]
                for op, item in group["offers"].items():
                    if master or op != "merit":
                        menu.row(button("guild_pick", item["label"], item["command"]))
                menu.row(back)
                return (
                    heading
                    + "\n"
                    + _literal(group["name"])
                    + "\n"
                    + _literal(group["detail"][:2500])
                )
            allowed = [
                item
                for row in book["groups"]
                for op, item in row["offers"].items()
                if master or op != "merit"
            ]
            if master:
                allowed.extend(book["presets"])
            item = next((o for o in allowed if o["command"] == selection), None)
            if not item or action not in ("guild_pick", "guild_apply"):
                raise LookupError
            if action == "guild_pick":
                menu.row(
                    button("guild_apply", book["confirm"], selection),
                    button("guild_cancel", menu.labels["sheet_cancel"]),
                )
                return "\n".join(
                    [
                        heading,
                        _literal(item["name"]),
                        item["label"],
                        _literal(item["detail"]),
                    ]
                )
            reply = json.loads(
                gm._resolve_turn(key, selection, revision, hero=actor, narrate=False)
            )
            if "error" in reply:
                raise ValueError(reply["error"])
    except (ValueError, LookupError) as error:
        menu.row(menu.button("refresh", key))
        return panel_error(menu.labels, error)
    revision = reply["revision"]
    menu.row(button("guild_menu", book["title"]), menu.button("refresh", key))
    return _literal(reply["last"])
