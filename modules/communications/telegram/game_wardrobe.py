"""Revision-bound clothing menus and saved outfits for a single character."""

import json
from collections import Counter

from .game_sheet import panel_error


class WardrobeMenu:
    WARDROBE = {
        "wardrobe",
        "garment",
        "looks",
        "look",
        "look_save",
        "dress",
        "closet_action",
        "garments",
    }

    def wardrobe_menu(self, gm, key, actor, revision, action, move, message):
        t = self.labels
        reply = {}
        try:
            with gm.db.transaction("telegram.wardrobe"):
                state = json.loads(gm.actor_state(key, actor))
                if (
                    state.get("revision") != revision
                    or state.get("mode") != "open"
                    or message is not None
                    and action != "look_save"
                ):
                    raise LookupError
                who = state["name"]
                can_edit = (
                    not state["ended"]
                    and not state.get("initiative")
                    and state["hp"] > 0
                )
                can_wear = (
                    not state["ended"]
                    and state["hp"] > 0
                    and (not state.get("initiative") or state["whose_turn"] == who)
                )
                if action in {"dress", "closet_action"} or message is not None:
                    if action == "dress":
                        if not can_wear:
                            raise ValueError
                        item, on = move
                        reply = json.loads(gm.gm_wear(key, who, item, on=on))
                        action = "wardrobe"
                    else:
                        if not can_edit:
                            raise ValueError
                        op, value = (
                            ("save", message.strip()) if message is not None else move
                        )
                        cmd = "launder" if op == "wash" else "wardrobe"
                        reply = gm.panel_action(
                            key, revision, cmd, {"op": op, "value": value, "hero": who}
                        )
                        action = (
                            "looks"
                            if op in {"wear", "delete", "save", "seed"}
                            else "wardrobe"
                        )
                    state = json.loads(gm.actor_state(key, who))
                    if reply.get("error") == "save_busy":
                        raise ValueError("save_busy")
                    if "error" in reply or state.get("revision") != reply["revision"]:
                        raise LookupError
                w = gm.wardrobe_view(state)
        except (LookupError, ValueError) as error:
            self.row(self.button("refresh", key), self.button("parties"))
            return panel_error(t, error)

        labels = w["labels"]

        def btn(kind, caption, value=0):
            return (*self.button(kind, key, value, state["revision"], caption), who)

        def change(op, value=""):
            return btn("closet_action", labels[op], [op, value])

        back = btn("wardrobe", t["btn_wardrobe"])
        looks = btn("looks", labels["title"])
        sets = w["looks"]["items"]
        lines = [who + " · " + t["btn_wardrobe"]]
        if isinstance(reply.get("result"), str):
            lines.append(reply["result"])
        if not w["near"]:
            lines.append(labels["away"])
        if action == "look_save":
            self.reply_prefix = f"/gm compose {self.callback}"
            lines.extend([labels["prompt"], t["sheet_reply"]])
            self.row(looks, back)
        elif action == "looks":
            lines.append(labels["title"] if sets else labels["empty"])
            for entry in sets:
                title = entry["name"]
                mark = "✓ " if title == w["looks"]["current"] else ""
                self.row(btn("look", mark + title, title))
            if can_edit:
                if w["can_save"]:
                    self.row(btn("look_save", labels["save"]))
                if w["can_seed"]:
                    self.row(change("seed"))
            self.row(back)
        elif action == "look":
            entry = next(x for x in sets if x["name"] == move)
            lines.extend([move, *entry["items"]])
            if can_edit:
                if move != w["looks"]["current"] and entry["available"]:
                    self.row(change("wear", move))
                self.row(change("delete", move))
            self.row(looks, back)
        elif action == "garment":
            source, item = move
            entry = next(x for x in w[source] if x["name"] == item)
            lines.extend([item, labels["categories"].get(entry["slot"], entry["slot"])])
            if entry["warning"]:
                lines.append(entry["warning"])
            if entry.get("about"):
                lines.append(entry["about"])
            occupied = next((x for x in w["worn"] if x["slot"] == entry["slot"]), None)
            if occupied and occupied["locked"]:
                lines.append(t["wear_lock"])
            elif can_wear and (source != "stash" or w["near"]):
                if source == "worn" or not occupied or occupied["name"] != item:
                    self.row(
                        btn(
                            "dress",
                            t["wear_off" if source == "worn" else "wear_on"],
                            [item, source != "worn"],
                        )
                    )
            if can_edit and w["near"]:
                if source != "worn":
                    self.row(change("pack" if source == "stash" else "store", item))
                if entry["dirty"]:
                    self.row(change("wash", item))
            self.row(back)
        else:
            which, page = move if action == "garments" else (None, 0)
            pool = [(k, x) for k in ("carried", "stash") for x in w[k]]

            def garment(k, x):
                prefix = {"worn": "✓ ", "carried": "👜 ", "stash": "▧ "}[k]
                title = prefix + x["name"]
                lines.append(title)
                self.row(btn("garment", title, [k, x["name"]]))

            if which is None:
                if report := w.get("weather"):
                    lines.append(report["summary"])
                    if can_edit:
                        for option in report["actions"]:
                            lines.append(option["label"] + " · " + option["changes"])
                            self.row(btn("closet_action", option["label"], [option["op"], ""]))
                for x in w["worn"]:
                    garment("worn", x)
                if not pool and not w["worn"]:
                    lines.append("—")
            if which is None and len(pool) > 8:
                counts = Counter(x["slot"] for _, x in pool)
                self.row(btn("garments", labels["all"], ["", 0]))
                for k, n in list(counts.items())[:16]:
                    self.row(
                        btn(
                            "garments",
                            f"{labels['categories'].get(k, k)} · {n}",
                            [k, 0],
                        )
                    )
                if not w["near"]:
                    for x in w["carried"][:8]:
                        garment("carried", x)
            else:
                subset = [(k, x) for k, x in pool if not which or x["slot"] == which]
                for k, x in subset[page * 8 : page * 8 + 8]:
                    garment(k, x)
                if page:
                    self.row(btn("garments", t["btn_back"], [which, page - 1]))
                if (page + 1) * 8 < len(subset):
                    self.row(btn("garments", t["btn_more"], [which, page + 1]))
                if which is not None:
                    self.row(back)
            self.row(looks, btn("inventory", t["btn_inventory"]))
        self.row(btn("select", t["btn_refresh"], who), self.button("parties"))
        return "\n".join(lines)
