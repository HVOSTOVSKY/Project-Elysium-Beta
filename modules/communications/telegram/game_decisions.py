"""Offer one hero's outstanding dilemmas, shared decisions and earlier outcomes."""

import json

from .game_sheet import _literal, panel_error

ACTIONS = {
    "dilemmas",
    "decision_pick",
    "decision_apply",
    "decision_cancel",
    "decision_log",
}


def render(menu, gm, key, actor, revision, action, move, message):
    t = menu.labels
    created, command, note = move

    def button(kind, title, value="", answer=""):
        return (
            *menu.button(kind, key, [created, value, answer], revision, title),
            actor,
        )

    try:
        with gm.db.transaction("telegram.decisions"):
            state = json.loads(gm.actor_state(key, actor))
            book = state.get("dilemmas")
            if (
                not actor
                or not book
                or state.get("created_at") != created
                or state.get("revision") != revision
                or state.get("name") != actor
                or message is not None
                and action != "decision_pick"
            ):
                raise LookupError
            if (
                action in {"decision_apply", "decision_cancel"} or message is not None
            ) and not menu.consume():
                raise LookupError
            heading = _literal(actor) + " · " + book["title"]
            if action == "decision_log":
                page = book["history"][command : command + 6]
                if command + 6 < len(book["history"]):
                    menu.row(button("decision_log", t["btn_more"], command + 6))
                menu.row(button("dilemmas", book["title"]))
                return "\n".join(
                    [
                        heading,
                        *(r["title"] + " · " + _literal(r["outcome"]) for r in page),
                    ]
                )
            if action in {"dilemmas", "decision_cancel"}:
                lines = [heading]
                for row in book["open"] + book["closed"]:
                    title = row["title"]
                    lines.append(
                        title + " · " + _literal(row.get("outcome") or row["prompt"])
                    )
                    if row.get("command"):
                        label = (
                            book["again"] + " · " + title if "outcome" in row else title
                        )
                        menu.row(button("decision_pick", label, row["command"]))
                if book["history"]:
                    menu.row(button("decision_log", book["journal"], 0))
                menu.row(menu.button("refresh", key))
                return "\n\n".join(lines)
            selected = next(
                (
                    r
                    for r in book["open"] + book["closed"]
                    if r.get("command") == command
                ),
                None,
            )
            if not selected or not command:
                raise LookupError
            if action == "decision_pick":
                if "prompt" in selected:
                    if message is None:
                        menu.reply_prefix = f"/gm compose {menu.callback}"
                        return "\n".join(
                            [
                                heading,
                                selected["prompt"],
                                book["hint"],
                                t["sheet_reply"],
                            ]
                        )
                    note = message.strip()
                    if not note.isprintable() or not 1 <= len(note) <= 120:
                        raise ValueError
                elif message is not None:
                    raise LookupError
                menu.row(
                    button("decision_apply", book["confirm"], command, note),
                    button("decision_cancel", t["sheet_cancel"]),
                )
                return "\n".join(
                    [
                        heading,
                        selected["title"],
                        _literal(note) if note else book["again"],
                    ]
                )
            move = command + ("|" + note if note else "")
            reply = json.loads(
                gm._resolve_turn(key, move, revision, hero=actor, narrate=False)
            )
            if "error" in reply:
                raise ValueError(reply["error"])
    except (LookupError, ValueError) as error:
        menu.row(menu.button("refresh", key))
        return panel_error(t, error)
    menu.row(menu.button("refresh", key), menu.button("parties"))
    return _literal(reply["last"])
