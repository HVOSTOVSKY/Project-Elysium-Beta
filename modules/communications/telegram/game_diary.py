"""Hero diary in a private campaign, bound to the selected sheet and revision."""

import json

from .game_sheet import panel_error

ACTIONS = {"diary", "diary_start", "diary_write", "diary_clear", "diary_confirm", "diary_compare"}


def render(menu, gm, key, actor, revision, action, page, message):
    t = menu.labels
    if menu.forum or not actor or type(page) is not int or page < 0:
        return t["stale"]

    def button(kind, label, index=0):
        return (*menu.button(kind, key, index, revision, label), actor)

    try:
        with gm.db.transaction("telegram.diary"):
            state = json.loads(gm.actor_state(key, actor))
            if (state.get("revision") != revision or state.get("name") != actor
                    or not state.get("diary") or (message is not None and action != "diary_write")):
                raise LookupError
            if action in ("diary_start", "diary_confirm") or message is not None:
                op = "diary_clear" if action == "diary_confirm" else action
                result = gm.panel_action(key, revision, "edit", {
                    "op": op, "hero": actor, "value": message, "confirm": action == "diary_confirm",
                })
                revision = result["revision"]
                state = json.loads(gm.actor_state(key, actor))
                action = "diary"
    except (ValueError, LookupError) as error:
        menu.row(menu.button("refresh", key))
        return panel_error(t, error)

    diary = state["diary"]
    labels = diary["labels"]
    lines = [labels["title"] + " · " + actor]
    writable = not state["ended"] and not state.get("initiative")
    if not diary["enabled"]:
        if writable:
            menu.row(button("diary_start", labels["start"]))
    elif action == "diary_write" and writable:
        menu.reply_prefix = f"/gm compose {menu.callback}"
        lines.extend([labels["write"], t["sheet_reply"]])
    elif action == "diary_clear" and writable:
        menu.row(button("diary_confirm", labels["confirm"]))
    else:
        compare = action == "diary_compare"
        rows = diary["comparison"] if compare else diary["entries"]
        lines.extend(rows[page * 5:page * 5 + 5] or [labels["empty"]])
        if page:
            menu.row(button(action, t["btn_back"], page - 1))
        if len(rows) > (page + 1) * 5:
            menu.row(button(action, t["btn_more"], page + 1))
        if not compare:
            menu.row(button("diary_compare", labels["compare"]))
            if writable:
                menu.row(button("diary_write", labels["write"]), button("diary_clear", labels["clear"]))
    if action != "diary":
        menu.row(button("diary", labels["title"]))
    menu.row(menu.button("refresh", key))
    return "\n".join(lines)
