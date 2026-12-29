"""Review and change public campaign timers from the clock panel."""

import json

from .game_sheet import panel_error

ACTIONS = {"timers", "timer_new", "timer_set", "timer_detail", "timer_remove", "timer_cancel"}


def render(menu, gm, key, actor, revision, action, move, message):
    t = menu.labels
    if not actor or (menu.forum and not menu.forum.owner()):
        return t["stale"]
    if message is not None and action != "timer_new":
        return t["stale"]

    def button(kind, data, label):
        return (*menu.button(kind, key, [created, data], revision, label), actor)

    try:
        with gm.db.transaction("telegram.timers"):
            state = json.loads(gm.actor_state(key, actor))
            created, data = move
            if (
                state.get("mode") != "open" or state.get("name") != actor
                or state.get("created_at") != created or state.get("revision") != revision
                or state.get("initiative") or "deadline" not in state["actions"]
            ):
                raise LookupError
            timers = state["simulation"]["deadlines"]
            now = state["simulation"]["minutes"]
            if (message is not None or action in {"timer_set", "timer_cancel", "timer_remove"}) and not menu.consume():
                raise LookupError
            if action == "timer_new":
                if message is None:
                    menu.reply_prefix = f"/gm compose {menu.callback}"
                    return t["timer_hint"] + "\n" + t["sheet_reply"]
                amount, _, title = message.strip().partition(" ")
                title = title.strip()
                if not (
                    amount.isascii() and amount.isdigit() and len(amount) <= 6
                    and 30 <= int(amount) <= 525600 and title.isprintable()
                    and 1 <= len(title) <= 80 and "|" not in title
                ):
                    return t["timer_hint"]
                menu.row(button("timer_set", [int(amount), title], t["timer_set"]),
                         button("timer_cancel", None, t["sheet_cancel"]))
                return t["timer_row"].format(minutes=int(amount), title=title)
            if action == "timer_detail":
                row = next((x for x in timers if x.get("id") == data), None)
                if not row:
                    raise LookupError
                menu.row(button("timer_remove", data, t["timer_remove"]),
                         button("timer_cancel", None, t["sheet_cancel"]))
                return t["timer_row"].format(minutes=row["до"] - now, title=row["что"])
            if action == "timer_set":
                minutes, title = data
                reply = json.loads(gm._resolve_turn(
                    key, f"deadline {minutes}|{title}", revision, hero=actor, narrate=False
                ))
                if "error" in reply:
                    raise ValueError(reply["error"])
                revision = reply["revision"]
            elif action == "timer_remove":
                reply = gm.panel_action(key, revision, "trigger_remove", {"value": data, "hero": actor})
                revision = reply["revision"]
            elif action == "timers":
                for row in timers:
                    if "id" in row:
                        label = t["timer_row"].format(minutes=row["до"] - now, title=row["что"])
                        menu.row(button("timer_detail", row["id"], label))
                menu.row(button("timer_new", None, t["timer_new"]))
                menu.row((*menu.button("clock", key, 0, revision), actor))
                return t["btn_timers"] if timers else t["timer_empty"]
    except (ValueError, LookupError) as error:
        menu.row(menu.button("refresh", key))
        return panel_error(t, error)
    return menu.open_panel(gm, "clock", key, 0, revision, actor)
