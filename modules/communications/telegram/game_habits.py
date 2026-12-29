"""Manage a single hero's routines through the campaign editor."""

import json

from .game_sheet import panel_error


class HabitPanels:
    HABIT_PANELS = {
        "habits",
        "habit_detail",
        "habit_progress",
        "habit_reset",
        "habit_confirm",
        "habit_templates",
        "habit_pick",
        "habit_all",
        "habit_toggle",
        "habit_delete",
        "habit_add",
        "habit_text",
    }

    def habit_panel(self, gm, key, actor, revision, name, move, message):
        t = self.labels
        times = gm.habit_triggers()
        captions = dict(zip(times, t["habit_times"], strict=True))

        def edit(**changes):
            nonlocal revision
            data = {"hero": actor, "op": "habit", **changes}
            revision = gm.panel_action(key, revision, "edit", data)["revision"]

        def button(kind, value=0, caption=None):
            return (
                *self.button(kind, key, value, revision, caption or t.get(kind)),
                actor,
            )

        page = move if name == "habits" else 0
        try:
            with gm.db.transaction("telegram.habits"):
                state = json.loads(gm.actor_state(key, actor))
                if (
                    not actor
                    or state.get("name") != actor
                    or state.get("revision") != revision
                    or state.get("mode") != "open"
                    or message is not None
                    and name != "habit_text"
                ):
                    raise LookupError
                if state["ended"] or state.get("initiative"):
                    raise ValueError
                rows = state.get("habits", [])
                available, free = gm.habit_options(state)
                if name in {"habit_toggle", "habit_delete"}:
                    page = move // 8
                    edit(index=move, delete=int(name == "habit_delete"))
                elif name == "habit_confirm":
                    edit(op="habit_reset")
                elif name in {"habit_pick", "habit_all"}:
                    if name == "habit_pick" and move not in available:
                        raise LookupError
                    edit(
                        op="habit_template",
                        template=move if name == "habit_pick" else "all",
                    )
                elif name == "habit_text" and message is not None:
                    edit(when=times[move], what=message.strip(), add=1)
                    page = len(rows) // 8
                if revision != state["revision"]:
                    state = json.loads(gm.actor_state(key, actor))
                    rows = state.get("habits", [])
                    available, free = gm.habit_options(state)
                for item in rows:
                    if item.get("template"):
                        item["what"] = gm.lines["routines"].get(
                            item["template"], item["what"]
                        )
        except (ValueError, LookupError) as error:
            self.row(self.button("refresh", key), self.button("parties"))
            return panel_error(t, error)

        lines = [t["btn_habits"] + " · " + actor]
        progress = gm.habit_learning(state)
        if name in ("habit_progress", "habit_reset"):
            lines.extend([progress["title"], progress["help"]])
            offset = move * 8 if type(move) is int else 0
            entries = progress["rows"]
            lines.extend(entries[offset : offset + 8])
            if offset:
                self.row(button("habit_progress", move - 1, t["btn_back"]))
            if offset + 8 < len(entries):
                self.row(button("habit_progress", move + 1, t["btn_more"]))
            if entries:
                if name == "habit_reset":
                    self.row(button("habit_confirm", caption=progress["confirm"]))
                else:
                    self.row(button("habit_reset", move, progress["reset"]))
        elif name == "habit_templates":
            offset = move * 8 if type(move) is int else 0
            for key_id, (when, what) in list(available.items())[offset : offset + 8]:
                self.row(button("habit_pick", key_id, captions[when] + " · " + what))
            if offset:
                self.row(button("habit_templates", offset // 8 - 1, t["btn_back"]))
            if offset + 8 < len(available):
                self.row(button("habit_templates", offset // 8 + 1, t["btn_more"]))
            if 0 < len(available) <= free:
                self.row(button("habit_all"))
        elif name == "habit_add":
            lines.append(t["habit_when"])
            for i, label in enumerate(t["habit_times"]):
                self.row(button("habit_text", i, label))
        elif name == "habit_text" and message is None:
            self.reply_prefix = f"/gm compose {self.callback}"
            lines.extend([t["habit_times"][move], t["habit_what"], t["sheet_reply"]])
        elif name == "habit_detail":
            h = rows[move]
            page = move // 8
            lines.extend([captions.get(h["when"], h["when"]), h["what"]])
            self.row(
                button(
                    "habit_toggle",
                    move,
                    t["habit_disable" if h["on"] else "habit_enable"],
                ),
                button("habit_delete", move),
            )
        else:
            page = min(page, max(0, (len(rows) - 1) // 8))
            if not rows:
                lines.append(t["habit_empty"])
            for i, h in enumerate(rows[8 * page : 8 * (page + 1)], 8 * page):
                label = ("✓ " if h["on"] else "○ ") + h["what"]
                self.row(button("habit_detail", i, label))
                lines.append(captions.get(h["when"], h["when"]) + " · " + label)
            if page:
                self.row(button("habits", page - 1, t["btn_back"]))
            if len(rows) > 8 * (page + 1):
                self.row(button("habits", page + 1, t["btn_more"]))
            if free:
                self.row(button("habit_add"))
            if available:
                self.row(button("habit_templates"))
            self.row(button("habit_progress", caption=progress["title"]))
            self.row(button("clock"))
            return "\n".join(lines)
        self.row(button("habits", page))
        return "\n".join(lines)
