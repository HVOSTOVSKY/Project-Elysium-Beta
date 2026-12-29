"""A private campaign draft shared by Telegram prompts and signed-in menu actions."""

import json
import secrets
import time


class WorldBuilder:
    def __init__(self, menu, gm):
        self.menu = menu
        self.gm = gm
        self.db = menu.db
        self.owner = (menu.ids[0], menu.user)
        self.b = menu.labels["builder"]

    def _load(self):
        return self.db.execute(
            "SELECT campaign, revision, data FROM telegram_world_drafts "
            "WHERE channel=? AND sender=? AND expires>?",
            (*self.owner, int(time.time())),
        ).fetchone()

    def _save(self):
        self.db.execute(
            "INSERT OR REPLACE INTO telegram_world_drafts VALUES(?,?,?,?,?,?)",
            (
                *self.owner,
                self.key,
                self.rev,
                json.dumps(self.data),
                int(time.time()) + 86400 * 7,
            ),
        )

    def _delete(self):
        self.db.execute(
            "DELETE FROM telegram_world_drafts WHERE channel=? AND sender=?", self.owner
        )

    def _button(self, action, arg="", caption=None):
        return self.menu.button(
            "builder", self.key, [action, arg], self.rev, caption or self.b[action]
        )

    def _stale(self):
        self.menu.row(self.menu.button("parties"))
        return self.menu.labels["stale"]

    def _summary(self, data, *, full=False):
        b = self.b
        lines = [b["open"]]
        for field in self.gm.world_fields:
            if value := data.get(field):
                short = value if full or len(value) <= 160 else value[:159] + "…"
                lines.append(f"{b[field]} · {short}")
        if not data.get("objective"):
            lines.append(b["free"])
        if not data.get("hero"):
            lines.append(b["hero_hint"])
        if data.get("style"):
            lines.append(f"{b['style']} · {b['styles'][data['style']]}")
        lines.append(b["counts"][data.get("people", "none")])
        if data.get("themes"):
            lines.append(" · ".join(b["topics"][key] for key in data["themes"]))
        return "\n".join(lines)

    def _card(self, notice=""):
        b = self.b
        row = self.menu.row
        button = self._button
        for group in (("title", "world"), ("premise", "hero"), ("tone", "era")):
            row(*(button("edit", field, b[field]) for field in group))
        travel = "map_free" if self.data.get("map_free", True) else "map_fixed"
        row(
            button("edit", "objective", b["objective"]),
            button("map", caption=b[travel]),
        )
        row(button("people"), button("style"), button("themes"))
        row(button("edit", "idea", b["idea"]), button("suggest"))
        row(button("start"))
        row(self.menu.button("parties"), button("discard"))
        return "\n\n".join(filter(None, [notice, self._summary(self.data)]))

    def _choices(self, field):
        b = self.b
        choices = {"people": b["counts"], "style": b["styles"], "themes": b["topics"]}[
            field
        ]
        selected = (
            self.data.get("themes", [])
            if field == "themes"
            else [self.data.get(field, "none" if field == "people" else "")]
        )
        buttons = [
            self._button("pick", [field, k], ("✓ " if k in selected else "") + label)
            for k, label in choices.items()
        ]
        for i in range(0, len(buttons), 2):
            self.menu.row(*buttons[i : i + 2])
        if field != "people":
            self.menu.row(self._button("clear", field))
        self.menu.row(self._button("done"))
        return b[field] + "\n\n" + self._summary(self.data)

    def _start(self):
        if not self.data.get("world") or not self.data.get("premise"):
            return self._card(self.b["required"])
        result = self.gm.start_blueprint(self.key, self.data)
        if "error" in result:
            return self._card(self.b["invalid"])
        self._delete()
        if not self.menu.forum and (seated := self.menu._seated()):
            self.menu._leave(seated)
        if result["awaiting_hero"]:
            return self.gm.sheet_action(
                self.key, "sheet", self.menu.labels, self.menu, revision=0
            )
        from ely.conversation import describe

        self.menu.scene(self.key, result)
        return describe(result, self.key, self.menu.labels, compact=True)

    def _edit(self, field, message):
        idea = field == "idea"
        limit = self.gm.idea_limit if idea else self.gm.world_fields[field]
        if message is None:
            self.data["_prompt"] = self.menu.callback
            self.menu.reply_prefix = f"/gm compose {self.menu.callback}"
            self.menu.row(self._button("clear", field), self._button("done"))
            hint = {
                "hero": "hero_hint",
                "objective": "goal_hint",
                "idea": "idea_hint",
            }.get(field)
            return "\n".join(
                filter(
                    None,
                    (
                        self.b[field],
                        self.data.get(field),
                        self.b.get(hint, ""),
                        self.b["edit"].format(limit=limit),
                        self.menu.labels["sheet_reply"],
                    ),
                )
            )
        try:
            self.data[field] = self.gm.blueprint_text(field, message)
        except ValueError:
            return self._card(self.b["invalid"])
        if idea:
            self.menu.row(self._button("confirm", "idea"), self._button("done"))
            return self.b["idea_share"] + "\n\n" + self.data["idea"]
        return self._card()

    def render(self, key, move, revision, message):
        action, arg = move
        with self.db.transaction("telegram.world"):
            self.db.execute("""CREATE TABLE IF NOT EXISTS telegram_world_drafts(
                channel TEXT, sender TEXT, campaign TEXT, revision TEXT, data TEXT,
                expires INTEGER, PRIMARY KEY(channel,sender))""")
            self.db.execute(
                "DELETE FROM telegram_world_drafts WHERE expires<=?",
                (int(time.time()),),
            )
            saved = self._load()
            self.key = saved[0] if saved else "p" + secrets.token_hex(8)
            self.data = json.loads(saved[2]) if saved else {}
            pending = self.data.pop("_prompt", None)
            if message is not None:
                # The original edit button identifies the reply. Its siblings have expired.
                if action != "edit" or key != self.key or pending != self.menu.callback:
                    return self._stale()
            elif action != "open" and (
                not saved or key != self.key or revision != saved[1]
            ):
                return self._stale()
            proposal = self.data.pop("_suggestion", None)
            self.rev = secrets.token_hex(12)
            if action == "confirm_discard":
                self._delete()
                self.menu.row(self.menu.button("parties"))
                return self.b["discarded"]
            if action == "start":
                self._save()
                return self._start()
            if action == "confirm":
                self._save()
            else:
                output = self._change(action, arg, message, proposal)
                self._save()
                return output

        # Generation may be slow. An edit or discard in the meantime wins.
        from_idea = arg == "idea"
        suggestion = (
            self.gm.plan_campaign(self.data["idea"])
            if from_idea
            else self.gm.suggest_opening(self.data)
        )
        with self.db.transaction("telegram.world.suggestion"):
            saved = self._load()
            if not saved or (saved[0], saved[1]) != (self.key, self.rev):
                return self._stale()
            if not suggestion:
                return self._card(self.b["unavailable"])
            self.data["_suggestion"] = suggestion
            self._save()
            self.menu.row(self._button("accept", arg), self._button("done"))
            if from_idea:
                return self._summary(suggestion, full=True)
            return "\n\n".join(f"{self.b[k]} · {v}" for k, v in suggestion.items())

    def _change(self, action, arg, message, proposal):
        if action == "edit":
            return self._edit(arg, message)
        if action in {"people", "style", "themes"}:
            return self._choices(action)
        if action == "pick":
            field, option = arg
            if field == "themes":
                selected = self.data.setdefault(field, [])
                if option in selected:
                    selected.remove(option)
                else:
                    selected.append(option)
                return self._choices(field)
            self.data[field] = option
        if action == "clear":
            self.data.pop(arg, None)
        if action == "map":
            self.data["map_free"] = not self.data.get("map_free", True)
        if action == "discard":
            self.menu.row(self._button("confirm_discard"), self._button("done"))
            return self.b["discard"] + "?"
        if action == "suggest":
            self.menu.row(self._button("confirm"), self._button("done"))
            return self.b["share"] + "\n\n" + self._summary(self.data)
        if action == "accept" and proposal:
            if arg == "idea":
                self.data.pop("idea", None)
            self.data.update(proposal)
        return self._card()
