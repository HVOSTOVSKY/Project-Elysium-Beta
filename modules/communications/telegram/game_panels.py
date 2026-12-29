"""Time and belongings for the selected hero, using private versioned callbacks."""

import json
from contextlib import nullcontext

from . import game_contacts, game_master
from .game_habits import HabitPanels
from .game_sheet import history_report, panel_error, profile, progress


def _item_label(labels, item):
    return labels["bag_" + item] if item in {"ration", "bandage"} else item


def _locked(info):
    return info.get("cursed") or not info.get("removable", True)


class GamePanels(HabitPanels):
    PANELS = {
        "profile",
        "surname",
        "contacts",
        "pet_care",
        "review_history",
        "history_sync",
        "progress",
        "clock",
        "datebook",
        "clinic",
        "advance",
        "alarm",
        "inventory",
        "workshop",
        "banking",
        "education",
        "jobs",
        "residence",
        "wardrobe",
        "inspect",
        "equip",
        "consume",
    }

    def next_study(self, gm, key, state):
        who, turn = state["name"], state["revision"]
        if (
            state.get("study_card") != [turn, who]
            or "education" not in state["actions"]
            or state.get("pending_scene") or state.get("scene_retry")
        ):
            return
        card = gm.education_board(state)
        for index, row in enumerate(card["варианты"]):
            if row["kind"] not in {"practicum", "assessment", "advance", "graduate", "stay", "confirm_exit"}:
                continue
            if row["available"]:
                caption = row["button"] + " · " + row["title"]
                self.row((*self.button("study_select", key, [state["created_at"], index], turn, caption), who))
                if row["kind"] != "stay":
                    break
        self.row((*self.button("education", key, 0, turn, gm.lines["education"]["title"]), who))

    def open_panel(self, gm, action, key, move, revision, actor):
        labels = self.labels
        try:
            with (
                nullcontext()
                if action == "advance"
                else gm.db.transaction("telegram.panel")
            ):
                state = json.loads(gm.actor_state(key, actor))
                if state.get("revision") != revision or state.get("mode") != "open":
                    raise LookupError
                who = state["name"]
                if action in {"review_history", "history_sync", "surname"} and self.forum:
                    raise LookupError
                if action == "contacts":
                    if (self.forum or state["ended"] or state.get("initiative") or actor != who
                            or not isinstance(move, list) or len(move) != 4 or move[0] != state["created_at"]):
                        raise LookupError
                    if move[1] == "apply":
                        if not self.consume():
                            raise LookupError
                        reply = gm.panel_action(key, revision, "edit", dict(move[2], hero=who, op="contacts"))
                        state = json.loads(gm.actor_state(key, who))
                        if reply["revision"] != state.get("revision"):
                            raise LookupError
                        move = [state["created_at"], "map", {}, 0]
                    contacts = gm.panel_view(state, state)["edit"].get("contacts")
                    if not contacts:
                        raise LookupError
                if action == "surname":
                    if (
                        state["ended"] or state.get("initiative") or actor != who
                        or not isinstance(move, list) or len(move) != 2
                        or move[0] != state["created_at"] or not self.consume()
                    ):
                        raise LookupError
                    reply = gm.panel_action(key, revision, "edit", {"hero": who, "op": "surname", "value": move[1]})
                    who = reply["hero"]
                    state = json.loads(gm.actor_state(key, who))
                    if reply["revision"] != state.get("revision"):
                        raise LookupError
                if action == "history_sync":
                    reply = gm.panel_action(key, revision, action, {"hero": who, "step": move})
                    state = json.loads(gm.actor_state(key, who))
                    if reply["revision"] != state.get("revision"):
                        raise LookupError
                if action == "pet_care":
                    created, command = move
                    if (self.forum or not actor or actor != who or created != state["created_at"]
                            or command not in {"pet feed", "pet play"} or "pet" not in state["actions"]
                            or state.get("scene_retry") or not self.consume()):
                        raise LookupError
                    reply = json.loads(gm._resolve_turn(key, command, revision, hero=who, narrate=False))
                    if "error" in reply:
                        raise ValueError(reply["error"])
                    state = json.loads(gm.actor_state(key, who))
                if action in {"advance", "alarm", "equip", "consume"}:
                    if (
                        state["ended"]
                        or state.get("initiative")
                        and state["whose_turn"] != who
                    ):
                        raise ValueError
                    if action == "advance":
                        if move.partition(" ")[0] not in state["actions"]:
                            raise ValueError
                        reply = json.loads(
                            gm._resolve_turn(key, move, revision, hero=who)
                        )
                    elif action == "alarm":
                        if "rest" not in state["actions"]:
                            raise ValueError
                        reply = gm.panel_action(
                            key, revision, "alarm", {"value": move, "hero": who}
                        )
                    elif action == "equip":
                        item, on, page = move
                        reply = json.loads(gm.gm_wear(key, who, item, on=on))
                    else:
                        item, page = move
                        reply = json.loads(gm.gm_use(key, who, item))
                    if "error" in reply:
                        raise ValueError(reply["error"])
                    state = json.loads(gm.actor_state(key, who))
                    if reply["revision"] != state.get("revision"):
                        raise LookupError
        except (ValueError, LookupError) as error:
            self.row(self.button("refresh", key), self.button("parties"))
            return panel_error(labels, error)

        def button(kind, value="", caption=None):
            return (*self.button(kind, key, value, state["revision"], caption), who)

        if action == "contacts":
            return game_contacts.render(self, button, state, contacts, move)
        if action in {"profile", "pet_care", "surname"}:
            if self.forum:
                return labels["stale"]
            panel = gm.panel_view(state, state)
            details = panel["hero_details"]
            result = profile(state, labels, gm.lines, details["injury_lines"] + details["effect_lines"])
            names = panel["edit"].get("surname", {})
            if names.get("line"):
                from .game_sheet import _literal

                result += "\n\n" + _literal(names["line"])
            if not state["ended"] and not state.get("initiative"):
                if contacts := panel["edit"].get("contacts"):
                    self.row(button("contacts", [state["created_at"], "map", {}, 0], contacts["title"]))
                for choice, label in names.get("choices", {}).items():
                    self.row(button("surname", [state["created_at"], choice], label))
            for option in panel["quick_moves"]:
                if option["text"].startswith("pet "):
                    self.row(button("pet_care", [state["created_at"], option["text"]], option["label"]))
            book = panel["leisure"]
            if book:
                self.row(button("leisure_menu", [book["tag"]], book["labels"]["title"]))
            game_master.links(self, button, gm.lines["master_labels"], state)
            self.row(button("portrait"), button("roster", 0))
            self.row(button("review_history", "", gm.lines["recovery"]["title"]))
        elif action in {"review_history", "history_sync"}:
            review = gm.panel_view(state, state)["edit"]["history_analysis"]
            result = history_report(self, button, review, state)
            if action == "history_sync":
                result = reply["result"] + "\n\n" + result
        elif action == "progress":
            result = progress(self, button, state, move)
        elif action == "residence":
            book = gm.panel_view(state, state)["residence"]
            if not book:
                return labels["stale"]
            result = self.housing_panel(button, state, book, move)
        elif action in {"jobs", "education"}:
            study = action == "education"
            verb = "education" if study else "jobhunt"
            choose = "study_select" if study else "job_select"
            if verb not in state["actions"] or not isinstance(move, int) or move < 0:
                return labels["stale"]
            card = gm.education_board(state) if study else gm.job_board(state)
            items = card["варианты"]
            start = 4 * move
            if start >= len(items):
                return labels["stale"]
            lines = [card["вопрос"] + " · " + who]
            for i, item in enumerate(items[start:start + 4], start):
                lines.append(item["label"])
                if item["available"]:
                    caption = item["button"] + " · " + item["title"]
                    target = [state["created_at"], i]
                    if not study:
                        target.append(card["tag"])
                    self.row(button(choose, target, caption))
            nav = []
            if move:
                nav.append(button(action, move - 1, labels["btn_back"]))
            if start + 4 < len(items):
                nav.append(button(action, move + 1, labels["btn_more"]))
            if nav:
                self.row(*nav)
            self.row(button("inventory", 0))
            result = "\n\n".join(lines)
        elif action == "banking":
            book = gm.panel_view(state, state)["banking"]
            if not book:
                return labels["stale"]
            lines = [who, book["summary"], book["terms"]]
            if not self.forum and book["statement"]:
                lines.extend([book["history"], *book["statement"]])
            for op in book["operations"]:
                self.row(button("bank_move", op["key"], op["label"]))
            self.row(button("inventory", 0))
            result = "\n".join(filter(None, lines))
        elif action == "workshop":
            book = gm.panel_view(state, state)["workshop"]
            if not book or type(move) is not int:
                return labels["stale"]
            result = self.workshop_panel(button, who, book, move)
        elif action == "clinic":
            result = self.clinic_panel(button, gm, state, move)
        elif action == "datebook":
            book = state["simulation"]["datebook"]
            pages = [
                (book[label], entries[start : start + 4])
                for group, label in (("week", "title"), ("later", "later_title"), ("distant", "distant_title"))
                if (entries := book[group])
                for start in range(0, len(entries), 4)
            ]
            if type(move) is not int or not 0 <= move < len(pages):
                return labels["stale"]
            title, items = pages[move]
            result = "\n".join([f"📅 {who} · {title}", *items])
            nav = []
            if move:
                nav.append(button("datebook", move - 1, labels["btn_back"]))
            if move + 1 < len(pages):
                nav.append(button("datebook", move + 1, labels["btn_more"]))
            if nav:
                self.row(*nav)
            self.row(button("clock", 0, labels["btn_clock"]))
        elif action in {"advance", "clock", "alarm"}:
            result = self.clock_panel(button, state)
            if action == "advance":
                result += "\n\n" + state["last"]
        elif action == "inspect":
            result = self.item_panel(button, state, gm.item_info(state, move[0]), *move)
        else:
            if action in {"equip", "consume"}:
                section = "wardrobe" if action == "equip" else "inventory"
            else:
                section, page = action, move
            result = self.bag_panel(button, state, section, page)
            if (section == "inventory" and "shop" in state["actions"]
                    and not state.get("scene_retry") and not state.get("pending_scene")):
                self.row(button("market_list", [state["created_at"], 0, "", "", ""], gm.lines["move_shop"]))
            if section == "inventory" and ("deposit" in state["actions"] or "purse_in" in state["actions"] or state.get("debt")):
                self.row(button("banking", 0, gm.lines["finance"]["title"]))
            if section == "inventory" and "education" in state["actions"] and not state.get("scene_retry") and not state.get("pending_scene"):
                self.row(button("education", 0, gm.lines["education"]["title"]))
            if section == "inventory" and "jobhunt" in state["actions"] and not state.get("scene_retry") and not state.get("pending_scene"):
                self.row(button("jobs", 0, gm.lines["finance"]["jobs"]))
            if section == "inventory" and "exchange" in state["actions"]:
                card = gm.panel_offers(state).get("choice_card")
                if card:
                    result += "\n\n" + card["вопрос"]
                    for i, row in enumerate(card["варианты"]):
                        if row["available"]:
                            self.row(button("exchange", [card["tag"], i], row["label"]))
                        else:
                            result += "\n· " + row["label"]
            if section == "inventory" and ("rent" in state["actions"] or
                                          ("leavehome" in state["actions"] and state.get("home"))):
                self.row(button("residence", [], gm.lines["residence"]["title"]))
            if section == "inventory" and "craft" in state["actions"]:
                self.row(button("workshop", 0, gm.lines["panel"]["workshop"]["title"]))
            if action == "consume":
                result += (
                    "\n" + labels["bag_applied"] + " · " + _item_label(labels, item)
                )
        self.row(button("select", who, labels["btn_refresh"]), self.button("parties"))
        return result

    @staticmethod
    def treatment_quote(state, offer):
        return [state.get("created_at"), offer["key"], offer["price"], offer["debt"]]

    def confirm_treatment(self, gm, key, actor, revision, quote):
        try:
            state = json.loads(gm.actor_state(key, actor))
        except ValueError:
            return None
        if state.get("revision") != revision or not state.get("clinic_title"):
            return None
        card = gm.panel_view(state, state)["clinic"]
        for offer in card["actions"] + card["hosp"]:
            if self.treatment_quote(state, offer) == quote:
                return offer["key"]
        return None

    def clinic_panel(self, button, gm, state, choice):
        card = gm.panel_view(state, state)["clinic"]
        title = f"{card['title']} · {state['name']}"
        if card["status"]:
            if wait := card.get("wait"):
                self.row(button("advance", f"wait {wait['minutes']}m", wait["label"]))
            return "\n".join((title, card["status"], card["remaining"]))
        offers = card["actions"] + card["hosp"]
        if not offers:
            return self.labels["stale"]
        if choice:
            offer = next((item for item in offers if item["key"] == choice), None)
            if not offer:
                return self.labels["stale"]
            self.row(
                button("clinic_back", "", self.labels["btn_back"]),
                button("clinic_confirm", self.treatment_quote(state, offer), self.labels["btn_clinic_confirm"]),
            )
            return title + "\n" + offer["label"]
        for offer in offers:
            self.row(button("clinic", offer["key"], offer["label"]))
        return f"{title}\n{self.labels['health']} · {state['hp']}/{state['max_hp']}"

    def clock_panel(self, button, state):
        t = self.labels
        minutes = state["simulation"]["minutes"]
        hm = f"{minutes // 60 % 24:02}:{minutes % 60:02}"
        alarm = state.get("alarm")
        wake = state.get("work_alarm")
        if wake and 0 < wake["at"] - minutes <= 720:
            alarm = wake["time"]
        lines = [
            f"{state['name']} · {state['simulation']['date']} · {hm}",
            t["alarm_title"] + " · " + (alarm or "—"),
        ]
        if card := state.get("shift_card") or state.get("calendar_card"):
            lines.append(("📅 " if card.get("kind") == "calendar" else "💼 ") + card["вопрос"])
            for i, option in enumerate(card["варианты"]):
                self.row(button("shift_pick", [card["tag"], i], option["label"]))
        if wake and alarm == wake["time"]:
            lines[-1] += " · 💼 " + wake["job"]
        book = state["simulation"].get("datebook")
        ahead = book.get("next_event") if book else None
        if ahead:
            lines.append(t["clock_next"] + " · " + ahead["label"])
        if "wait" in state["actions"]:
            self.row(
                *(
                    button("advance", f"wait {n}m", t[label])
                    for n, label in (
                        (15, "clock_short"),
                        (60, "clock_hour"),
                        (180, "clock_long"),
                    )
                )
            )
            self.row(button("advance", "wait 19:00", t["clock_evening"]))
            if ahead:
                delta = min(1440, ahead["at"] - minutes)
                caption = (
                    t["clock_event"] if delta == ahead["at"] - minutes else "+24 h"
                )
                self.row(button("advance", f"wait {delta}m", caption))
        if "rest" in state["actions"]:
            label = t["clock_wake"].format(time=alarm) if alarm else t["clock_sleep"]
            self.row(button("advance", "rest " + (alarm or "natural"), label))
            for pair in (("07:00", "08:00"), ("09:00", "10:00")):
                self.row(
                    *(
                        button("alarm", hm, ("● " if alarm == hm else "") + hm)
                        for hm in pair
                    )
                )
            if alarm:
                self.row(button("alarm", "off", t["clock_off"]))
        book = state["simulation"].get("datebook")
        if book and any(book[key] for key in ("week", "later", "distant")):
            self.row(button("datebook", 0, book["title"]))
        if "deadline" in state["actions"] and not state.get("initiative") and (
            not self.forum or self.forum.owner()
        ):
            self.row(button("timers", [state["created_at"], None]))
        if "pledge" in state["actions"]:
            self.row(button("words", [state["created_at"], 0]))
        self.row(button("habits", 0))
        return "\n".join(lines)

    def housing_panel(self, button, state, book, move):
        lines = [state["name"] + " · " + book["title"], book["summary"]]
        if not move:
            for section in book["groups"]:
                self.row(button("residence", [section["key"], 0], section["title"]))
            self.row(button("inventory", 0))
            return "\n".join(lines)
        key, start, *selected = move
        group = next((x for x in book["groups"] if x["key"] == key), None)
        if not group:
            return self.labels["stale"]
        lines.append(group["title"])
        if selected:
            op = next((x for x in group["items"] if x["key"] == selected[0] and x["enabled"]), None)
            if not op:
                return self.labels["stale"]
            lines.extend([op["title"], op["detail"]])
            self.row(button("home_confirm", [state["created_at"], key, op["key"]], book["confirm"]),
                     button("home_cancel", [key, start], self.labels["btn_back"]))
        else:
            for op in group["items"][start:start + 6]:
                caption = op["title"]
                if key.startswith("r") or op["key"] == "return":
                    caption = " · ".join(filter(None, (op["label"], caption)))
                if op["detail"] or not op["enabled"]:
                    lines.append(" · ".join(filter(None, (caption, op["detail"]))))
                if op["enabled"]:
                    if op["key"] == "hide":
                        self.row(button("home_hide", [state["created_at"], key, op["key"]], caption))
                    elif key.startswith("d") or op["key"] in ("leave", "search"):
                        self.row(button("residence", [key, start, op["key"]], caption))
                    else:
                        self.row(button("home_move", [state["created_at"], key, op["key"]], caption))
            if start + 6 < len(group["items"]):
                self.row(button("residence", [key, start + 6], self.labels["btn_more"]))
            back = [key, start - 6] if start else []
            self.row(button("residence", back, self.labels["btn_back"]))
        return "\n".join(filter(None, lines))

    def leisure_panel(self, gm, key, actor, revision, action, move, message):
        t = self.labels
        state = json.loads(gm.actor_state(key, actor))
        if state.get("revision") != revision or state.get("mode") != "open":
            return t["stale"]
        book = gm.panel_view(state, state)["leisure"]
        if not book or not move or move[0] != book["tag"]:
            return t["stale"]
        labels = book["labels"]

        def button(kind, caption, *args):
            return (*self.button(kind, key, [book["tag"], *args], revision, caption), actor)

        if action != "leisure_ask" and message is not None:
            return t["stale"]
        if action in {"leisure_confirm", "leisure_cancel"} and not self.consume():
            return t["stale"]
        if action == "leisure_confirm":
            data = {"hero": actor, "tag": move[0], "operation": move[1], "amount": move[2]}
            self.row(self.button("refresh", key), self.button("parties"))
            try:
                return gm.panel_action(key, revision, "leisure", data)["result"]
            except ValueError as error:
                return panel_error(t, error, "stale")
        lines = [actor, f"{labels['available']} · {book['available']} {book['unit']}"]
        if action == "leisure_ask":
            op = move[1]
            if op not in book["games"]:
                return t["stale"]
            if message is None:
                self.reply_prefix = f"/gm compose {self.callback}"
                lines.extend([labels[op], labels["stake"], t["sheet_reply"]])
            else:
                amount = message.strip()
                if not (amount.isascii() and amount.isdecimal() and len(amount) <= 10
                        and 0 < int(amount) <= book["available"]):
                    return t["illegal"]
                lines.append(f"{labels[op]} · {labels['stake']} {int(amount)} {book['unit']}")
                self.row(
                    button("leisure_confirm", gm.lines["finance"]["confirm"], op, int(amount)),
                    button("leisure_cancel", t["btn_back"]),
                )
        else:
            lines.extend([labels["rules"], book["last"]])
            if book["available"]:
                self.row(*(button("leisure_ask", labels[k], k) for k in book["games"]))
            self.row((*self.button("profile", key, "", revision), actor))
        return "\n".join(filter(None, lines))

    def bank_request(self, gm, key, actor, revision, operation, amount):
        state = json.loads(gm.actor_state(key, actor))
        if not actor or state.get("revision") != revision:
            return self.labels["stale"]
        book = gm.panel_view(state, state)["banking"]
        op = next((row for row in book.get("operations", []) if row["key"] == operation), None)
        if not op:
            return self.labels["stale"]
        labels = gm.lines["finance"]
        lines = [actor, book["summary"], book["terms"], op["label"]]
        if amount is None:
            self.reply_prefix = f"/gm compose {self.callback}"
            lines.extend([labels["amount"] + " · " + op["hint"], self.labels["sheet_reply"]])
        else:
            try:
                command = gm.panel_command(key, "bank_move", {
                    "hero": actor, "operation": operation, "amount": amount,
                })
            except ValueError:
                return self.labels["illegal"]
            lines[-1] += " · " + command.split()[1]
            self.row(
                (*self.button("bank_confirm", key, [state["created_at"], command], revision, labels["confirm"]), actor),
                (*self.button("bank_cancel", key, "", revision, self.labels["btn_back"]), actor),
            )
        return "\n".join(filter(None, lines))

    def workshop_panel(self, button, who, book, page):
        rows = book["recipes"]
        lines = [f"{book['title']} · {who}"]
        start = max(0, page) * 4
        for row in rows[start:start + 4]:
            lines.append(row["name"] + "\n" + row["summary"])
            if row["ready"]:
                self.row(button("workshop_make", row["name"], book["make"] + " · " + row["name"]))
        nav = []
        if page:
            nav.append(button("workshop", page - 1, self.labels["btn_back"]))
        if start + 4 < len(rows):
            nav.append(button("workshop", page + 1, self.labels["btn_more"]))
        if nav:
            self.row(*nav)
        if not self.forum or self.forum.owner():
            self.row(button("workshop_add", "", book["add"]))
            if not rows:
                lines.append(book["hint"] + "\n" + book["example"])
        self.row(button("inventory", 0))
        return "\n\n".join(lines)

    def bag_panel(self, button, state, section, page):
        t = self.labels
        gear = state.get("gear", {})
        things = state.get("things", {})
        clothing = section == "wardrobe"
        items = [(item, 1, True) for item in gear.values()] if clothing else []
        items.extend(
            (item, n, False)
            for item, n in state["bag"].items()
            if n and bool(things.get(item, {}).get("slot")) == clothing
        )
        page = min(page, max(0, (len(items) - 1) // 8))
        lines = [t["btn_" + section] + " · " + state["name"]]
        for item, n, worn in items[page * 8 : (page + 1) * 8]:
            caption = _item_label(t, item)
            if worn:
                caption = "✓ " + caption
            else:
                caption += f" × {n}"
            lines.append(caption)
            self.row(button("inspect", [item, worn, section, page], caption))
        if not items:
            lines.append("—")
        nav = []
        if page:
            nav.append(button(section, page - 1, t["btn_back"]))
        if (page + 1) * 8 < len(items):
            nav.append(button(section, page + 1, t["btn_more"]))
        if nav:
            self.row(*nav)
        self.row(button("inventory" if clothing else "wardrobe", 0))
        return "\n".join(lines)

    def item_panel(self, button, state, details, item, worn, section, page):
        t = self.labels
        info = state.get("things", {}).get(item, {})
        gear = state.get("gear", {})
        slot = info.get("slot")
        count = state["bag"].get(item, 0)
        lines = [state["name"] + " · " + _item_label(t, item)]
        lines.append(details["category"])
        if details["effect"]:
            lines.append(details["effect"])
        if info.get("about"):
            lines.append(info["about"])
        if slot:
            lines.append(t["bag_worn" if worn else "bag_stored"] + " · " + slot)
        else:
            lines.append(t["bag_count"] + " · " + str(count))
        if not state["ended"] and (
            not state.get("initiative") or state["whose_turn"] == state["name"]
        ):
            if slot:
                old = gear.get(slot)
                if old and _locked(state["things"][old]):
                    lines.append(t["wear_lock"])
                elif worn or old != item:
                    label = t["wear_off" if worn else "wear_on"]
                    self.row(button("equip", [item, not worn, page], label))
            elif details["usable"] and count:
                self.row(button("consume", [item, page], t["bag_use"]))
            if count and not worn and details.get("sell_label"):
                self.row(button("advance", "sell " + item, details["sell_label"]))
            if count and not worn and state.get("handoff"):
                self.row(button("give_pick", [state["created_at"], item, 0], state["handoff"]["title"]))
        self.row(button(section, page))
        return "\n".join(lines)
