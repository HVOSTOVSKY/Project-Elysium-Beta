"""Private character and campaign settings backed by the shared Game Master."""

import json

from .game_sheet import _literal, ancestry, panel_error


def links(menu, button, labels, state):
    if not (state["ended"] or state.get("initiative") or state.get("awaiting_hero")):
        created = state.get("created_at", 0)
        menu.row(
            button("master", [created, "race"], labels["race"]),
            button("master", [created, "party"], "⚙ " + labels["party"]),
        )


def render(menu, gm, key, who, revision, move, message):
    t = menu.labels
    try:
        with gm.db.transaction("telegram.master"):
            if menu.forum or not who or type(revision) is not int:
                raise LookupError
            created, page, *args = move
            table = json.loads(gm.gm_state(key))
            if (
                table.get("mode") != "open"
                or table.get("created_at", 0) != created
                or table["revision"] != revision
            ):
                raise LookupError
            if table["ended"] or table.get("initiative") or table.get("awaiting_hero"):
                raise ValueError
            selected = gm.player_focus(key, menu.table_address()[0], menu.user, table)
            if selected != table["name"] and selected not in table.get("heroes", {}):
                selected = ""
            if who != (selected or table["acting_hero"]):
                raise LookupError
            if message is not None:
                if page != "field":
                    raise LookupError
                page, args = (
                    "fields",
                    [
                        "edit",
                        {"op": "racefield", "field": args[0], "value": message.strip()},
                    ],
                )
            if page == "cancel_reset" or len(args) >= 2 and args[-2] == "conduct_reset":
                if not menu.consume():
                    raise LookupError
                page = "party"
            receipt = ""
            if len(args) >= 2:
                *args, action, data = args
                reply = gm.panel_action(key, revision, action, {**data, "hero": who})
                revision = reply["revision"]
                if action == "conduct_reset":
                    receipt = reply["result"]
            state = json.loads(gm.actor_state(key, who))
            if state.get("revision") != revision or state.get("name") != who:
                raise LookupError
            cards = gm.panel_view(state, state)
    except (ValueError, LookupError) as error:
        menu.row(menu.button("refresh", key), menu.button("parties"))
        return panel_error(t, error)

    def button(text, target, *values):
        payload = [created, target, *values]
        return (*menu.button("master", key, payload, revision, text), who)

    labels = cards["edit"]["master_labels"]
    if page in {"race", "fields", "field", "signs", "pace", "target"}:
        lines = _ancestry(
            menu, button, cards["edit"], page, args, who, ancestry(state, gm.lines)
        )
        parent = "race"
    else:
        lines = _campaign(menu, button, cards, page, args, gm.lines)
        parent = "party"
    if page == "reset":
        menu.row(button(t["sheet_cancel"], "cancel_reset"))
    elif page != parent:
        menu.row(button(labels[parent], parent))
    else:
        menu.row(
            (*menu.button("profile", key, "", revision), who),
            (*menu.button("select", key, who, revision, t["btn_refresh"]), who),
        )
    if receipt:
        lines.insert(0, receipt)
    return "\n".join(lines)


def _ancestry(menu, button, edit, page, args, who, summary):
    info = edit["race_info"]
    labels = edit["master_labels"]
    lines = [labels["race"] + " · " + _literal(who), *summary]
    signs = info["sign_labels"]
    if page == "signs":
        for key in info["all_entries"]:
            label = ("✓ " if key in info["entries"] else "") + signs[key]
            menu.row(button(label, page, "edit", {"op": "raceentry", "value": key}))
    elif page in {"fields", "field"}:
        for field in info["fields"]:
            if page == "field" and field["name"] != args[0]:
                continue
            if field["own"] or page == "field":
                lines.append(field["label"] + " · " + (_literal(field["value"]) or "—"))
            if page == "fields":
                menu.row(button(field["label"], "field", field["name"]))
        if page == "field":
            menu.reply_prefix = f"/gm compose {menu.callback}"
            lines.extend([labels["ancestry_clear"], menu.labels["sheet_reply"]])
            menu.row(button(labels["ancestry_fields"], "fields"))
    elif page == "pace":
        lines.append(labels["pace"])
        for key, value in (
            ("one_day", "быстро"),
            ("three_days", "медленно"),
            ("instant_change", "сразу"),
        ):
            menu.row(button(labels[key], "target", value))
    elif page == "target":
        lines.append(labels["transform"])
        for item in info["targets"]:
            menu.row(
                button(
                    item["label"],
                    "race",
                    "edit",
                    {"op": "racetf", "value": item["key"], "pace": args[0]},
                )
            )
        menu.row(button(labels["pace"], "pace"))
    else:

        def control(label, value):
            return button(
                labels[label], "race", "edit", {"op": "racectl", "value": value}
            )

        menu.row(
            button(labels["ancestry_fields"], "fields"),
            button(labels["ancestry_signs"], "signs"),
        )
        if info["tf"]:
            menu.row(control("back_stage", "откат"), control("advance", "+1"))
            toggle = (
                control("resume", "дальше")
                if info["paused"]
                else control("pause", "пауза")
            )
            menu.row(toggle, control("revert", "вернуть"))
        else:
            menu.row(button(labels["transform"], "pace"))
            if info["can_revert"]:
                menu.row(control("previous", "прежнее"))
    return lines


def _campaign(menu, button, cards, page, args, lines_gm):
    e, party = cards["edit"], cards["party_life"]
    labels = e["master_labels"]
    lines = [
        labels["party"] + " · " + _literal(party["title"]),
        labels["era"] + " · " + e["era_labels"][e["era"]],
    ]
    if e["fiats"] and e["currency"]:
        lines.append(labels["currency"] + " · " + _literal(e["currency"]))
    selected = [
        item["label"]
        for group in party["conduct"]
        for item in group["items"]
        if item["on"]
    ]
    if selected:
        lines.append(labels["style"] + " · " + ", ".join(selected))

    def choice(label, on, target, action, **data):
        offset = args if target == "topics" else []
        menu.row(button(("✓ " if on else "") + label, target, *offset, action, data))

    if page == "party":
        menu.row(
            button(
                labels["mode"].replace("{}", party["mode_label"]),
                page,
                "party_mode",
                {},
            )
        )
        menu.row(button(labels["era"], "era"), button(labels["cast"], "cast"))
        if e["fiats"]:
            menu.row(button(labels["currency"], "currency"))
        menu.row(button(labels["style"], "styles"), button(labels["topics"], "topics"))
        for group in party["conduct"]:
            menu.row(button(group["title"], "conduct." + group["key"]))
        if selected:
            menu.row(button(labels["default_style"], "reset"))
    elif page == "reset":
        lines.append(labels["default_style"])
        menu.row(button(lines_gm["practice"]["confirm"], "party", "conduct_reset", {}))
    elif page == "era":
        for key in e["eras"]:
            choice(
                e["era_labels"][key],
                key == e["era"],
                "party",
                "edit",
                op="era",
                value=key,
            )
    elif page == "currency":
        units = e["fiats"]
        for start in range(0, len(units), 3):
            menu.row(*(
                button(("✓ " if unit == e["currency"] else "") + unit,
                       "party", "edit", {"op":"currency", "value":unit})
                for unit in units[start:start+3]
            ))
    elif page == "cast":
        for item in party["people_modes"]:
            choice(
                item["label"],
                item["key"] == party["people"],
                "party",
                "people_mode",
                value=item["key"],
            )
    elif page in {"styles", "topics"}:
        index = args[0] if args else 0
        styles = page == "styles"
        items = (
            party["presets"]
            if styles
            else [{"key": k, "label": v} for k, v in lines_gm["topics"].items()]
        )
        lines.append(labels["style" if styles else "topics"])
        for item in items[index : index + 6]:
            k, label = item["key"], item["label"]
            if styles:
                lines.append(label + " · " + item["about"])
                choice(label, k == party["preset"], "party", "conduct_preset", value=k)
            else:
                enabled = any(t["key"] == k for t in party["themes"])
                choice(label, enabled, page, "theme_toggle", value=k)
        if index:
            menu.row(button(menu.labels["btn_back"], page, index - 6))
        if index + 6 < len(items):
            menu.row(button(menu.labels["btn_more"], page, index + 6))
    else:
        group = next(
            group for group in party["conduct"] if "conduct." + group["key"] == page
        )
        lines.append(group["title"])
        for item in group["items"]:
            choice(item["label"], item["on"], page, "conduct_toggle", value=item["key"])
    return lines
