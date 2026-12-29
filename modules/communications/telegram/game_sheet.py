"""Read-only character sheets and campaign progress in the Telegram menu."""

from .cards import _fold


def panel_error(labels, error, default="illegal"):
    if str(error) == "save_busy":
        return labels["save_busy"]
    return labels["stale" if isinstance(error, LookupError) else default]


def _literal(value):
    return str(value).translate(
        str.maketrans(
            {"<": "‹", ">": "›", "&": "&amp;", "`": "ˋ", "*": "∗", "[": "［", "]": "］"}
        )
    )


def ancestry(state, lines, *, fields=False):
    options, ui = lines["master"], lines["master_labels"]
    rows = [options["ancestry"][state.get("race", "human")]]
    if transition := state.get("transition"):
        target = options["ancestry"][transition["to"]]
        pace = ui["three_days" if transition["pace"] == 3 else "one_day"]
        status = "⏸" if transition["paused"] else "→"
        rows.append(f"{status} {target} · {transition['stage']}/3 · {pace}")
    signs = [
        options["signs"][k] for k in state.get("signs", ()) if k in options["signs"]
    ]
    if signs:
        rows.append(" · ".join(signs))
    if fields:
        values = state.get("features", {})
        rows.extend(
            f"{label} · {_literal(values[k])}"
            for k, label in options["features"].items()
            if values.get(k)
        )
    return rows


def profile(state, labels, lines_gm, conditions=()):
    fields = labels["table_fields"]
    actions = labels["table_actions"]
    who = _literal(state["name"])
    if state.get("role"):
        who += " · " + _literal(state["role"])
    stats = [f"{fields['hp']} {state['hp']}/{state['max_hp']}"]
    if state.get("mana_max"):
        stats.append(f"{fields['mana']} {state.get('mana', 0)}/{state['mana_max']}")
    economy = state.get("economy", {})
    if economy.get("mode") == "barter":
        stats.append(lines_gm["panel"]["barter"])
    else:
        stats.append(f"{fields['money']} {state.get('coins', 0)} {economy.get('unit', '')}".rstrip())
    lines = [f"**{who}**", " · ".join(stats)]
    traits = state.get("traits", {})
    if traits:
        lines.append(
            " · ".join(
                f"{label} {traits[key]:+d}"
                for key, label in zip(
                    ("тело", "ловкость", "ум", "дух"),
                    labels["sheet_traits"],
                    strict=True,
                )
                if type(traits.get(key)) is int
            )
        )
    if state.get("form"):
        lines.append(actions["gm_form"] + " · " + _literal(state["form"]))
    if (state.get("race", "human") != "human" or state.get("transition")
            or state.get("features") or state.get("signs")):
        lines.append(_fold(lines_gm["master_labels"]["race"], ancestry(state, lines_gm, fields=True)))
    if state.get("harvest_line"):
        lines.append(_literal(state["harvest_line"]))
    if state.get("household_line"):
        lines.append(_literal(state["household_line"]))
    if state.get("kinship_line"):
        lines.append(_literal(state["kinship_line"]))
    if state.get("reputation_line"):
        lines.append(_literal(state["reputation_line"]))
    if state.get("neighborhood_line"):
        lines.append(_literal(state["neighborhood_line"]))
    if state.get("pet_line"):
        lines.append(_literal(state["pet_line"]))
    if state.get("hobby_line"):
        lines.append(_literal(state["hobby_line"]))
    lines.extend(_literal(row) for row in conditions)
    if state.get("conditions"):
        lines.append(
            _fold(
                actions["gm_body"],
                [
                    f"**{_literal(part)}** · {_literal(condition)}"
                    for part, condition in state["conditions"].items()
                ],
            )
        )
    look = [_literal(note) for note in state.get("wear_status") or ()]
    if state.get("look"):
        look.append(_literal(state["look"]))
    if look:
        lines.append(_fold(actions["gm_look"], look))
    if state.get("backstory"):
        lines.append(_fold(actions["gm_backstory"], [_literal(state["backstory"])]))
    return "\n\n".join(lines)


def progress(menu, button, state, start):
    clocks = list(state.get("clocks", {}).items())
    labels = menu.labels
    lines = [f"**{labels['btn_progress']}** · {len(clocks)}"]
    for name, clock in clocks[start : start + 8]:
        total = max(1, clock["size"])
        value = min(total, max(0, clock["progress"]))
        slots = min(total, 12)
        filled = value * slots // total
        bar = "▰" * filled + "▱" * (slots - filled)
        lines.append(f"{_literal(name)}\n{bar}  {value}/{total}")
    pages = [
        button("progress", offset, labels[label])
        for offset, label in ((start - 8, "btn_back"), (start + 8, "btn_more"))
        if 0 <= offset < len(clocks)
    ]
    if pages:
        menu.row(*pages)
    return "\n\n".join(lines)


def journal(menu, gm, key, state, move, revision, actor):
    labels = menu.labels
    menu.row(menu.button("refresh", key), menu.button("parties"))
    if (not isinstance(move, list) or len(move) != 2 or move[0] != state.get("created_at")
            or state["revision"] != revision):
        return labels["stale"]
    page = gm.journal_page(key, move[1], revision)
    if "error" in page:
        return labels["stale"]
    items = page["entries"][:6]
    if len(page["entries"]) > len(items):
        button = menu.button("journal", key, [move[0], items[-1]["turn"]], revision, labels["btn_more"])
        menu.row((*button, actor))
    lines = [labels["btn_journal"] + " · " + _literal(state["name"])]
    for row in reversed(items):
        heading = str(row["turn"])
        if row.get("spoken"):
            heading += " · " + _literal(row["action"])
        lines.append(f"**{heading}**\n" + _literal(row["text"]))
    return "\n\n".join(lines if items else [*lines, "—"])


def history_report(menu, button, review, state):
    t = review["labels"]
    lines = ["**" + t["title"] + "**", t["help"]]
    for step in review["steps"]:
        lines.append(step["title"] + " · " + step["what"])
        if not state["ended"] and step["need"]:
            menu.row(
                button("history_sync", step["key"], t["apply"] + " · " + step["title"])
            )
    for item in review.get("family_candidates", []):
        lines.append(("" if item["safe"] else t["uncertain"] + " · ") + _literal(item["text"]))
    for report in review["reports"]:
        lines.append("**" + _literal(report["hero"]) + "**")
        for name, value in report["recoverable_scales"].items():
            lines.append(_literal(name) + " · " + str(value))
        for item in report["habit_candidates"]:
            lines.append(item["text"] if item["safe"] else t["uncertain"])
            lines.append(_literal(item["evidence"]))
    if not state["ended"] and review["pending"]:
        menu.row(button("history_sync", "", t["sync"]))
    if not state["ended"] and not state.get("initiative"):
        menu.row(button("habits", 0, t["habits"]))
    return "\n".join(lines)
