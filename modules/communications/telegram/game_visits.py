"""Review, start and end temporary visits from the selected party's people menu."""

import json

from .game_sheet import panel_error

ACTIONS = {"visits", "visit_text", "visit_end", "visit_apply", "visit_cancel"}


def render(menu, gm, key, actor, revision, action, move, message):
    t = menu.labels
    if not actor or (menu.forum and not menu.forum.owner()) or (message is not None and action != "visit_text"):
        return t["stale"]
    created, data = move

    def button(kind, label, value=None):
        return (*menu.button(kind, key, [created, value], revision, label), actor)

    try:
        with gm.db.transaction("telegram.visits"):
            state = json.loads(gm.actor_state(key, actor))
            if (state.get("name") != actor or state.get("mode") != "open" or state.get("revision") != revision
                    or state.get("created_at") != created or "visit" not in state["actions"]):
                raise LookupError
            if (message is not None or action in {"visit_apply", "visit_cancel"}) and not menu.consume():
                raise LookupError
            guests = state["simulation"]["visits"]
            if action == "visits":
                lines = [t["btn_visits"]]
                for guest in guests:
                    title = " · ".join(guest[k] for k in ("name", "reason", "place"))
                    lines.append(t["timer_row"].format(minutes=guest["remaining"], title=title))
                    menu.row(button("visit_end", t["visit_end"].format(name=guest["name"]), guest["name"]))
                if len(guests) > 1:
                    menu.row(button("visit_end", t["visit_all"], ""))
                menu.row(button("visit_text", t["visit_new"]))
                menu.row((*menu.button("people", key, 0, revision), actor), menu.button("refresh", key))
                return "\n".join(lines)[:3400]
            if action in {"visit_text", "visit_end"}:
                if action == "visit_text":
                    if message is None:
                        menu.reply_prefix = f"/gm compose {menu.callback}"
                        return t["visit_hint"] + "\n" + t["sheet_reply"]
                    body = message.strip()
                    if not body or len(body) > 200 or not body.isprintable():
                        raise ValueError
                    command = "visit open|" + body
                    text = t["visit_new"] + " · " + body
                else:
                    if not guests or (data and not any(g["name"] == data for g in guests)):
                        raise LookupError
                    command = "visit end|" + data if data else "visit clear"
                    text = t["visit_end"].format(name=data) if data else t["visit_all"]
                menu.row(button("visit_apply", t["visit_save"], command), button("visit_cancel", t["sheet_cancel"]))
                return text
            if action == "visit_apply":
                reply = json.loads(gm._resolve_turn(key, data, revision, hero=actor, narrate=False))
                if "error" in reply:
                    raise ValueError(reply["error"])
                revision = reply["revision"]
    except (ValueError, LookupError) as error:
        menu.row(menu.button("refresh", key))
        return panel_error(t, error)
    return render(menu, gm, key, actor, revision, "visits", [created, None], None)
