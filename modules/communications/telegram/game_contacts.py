"""Paginated private contact map for the selected hero."""

from .game_sheet import _literal


def render(menu, button, state, card, move):
    stage, data, offset = move[1:]
    edges = card["edges"]
    people = list(state["npcs"])
    lines = [card["title"] + " · " + card["owner"]]

    def go(label, page, values=None, start=0):
        return button(
            "contacts", [state["created_at"], page, values or {}, start], label
        )

    def listing(items, row):
        for item in items[offset : offset + 6]:
            row(item)
        nav = []
        if offset:
            nav.append(go("←", stage, data, offset - 6))
        if len(items) > offset + 6:
            nav.append(go("→", stage, data, offset + 6))
        if nav:
            menu.row(*nav)

    if stage == "map":
        if card["rivals"]:
            lines.append(card["rivals_title"] + " · " + ", ".join(card["rivals"][:4]))
        if not edges:
            lines.append(card["empty"])
        listing(edges, lambda r: lines.append(r["text"]))
        menu.row(go(card["add"], "source"))
        if edges:
            menu.row(go(card["remove"], "remove"))
            menu.row(
                go(card["drop"], "drop"),
                go(card["clear"], "preview", {"value": "clear"}),
            )
        menu.row(button("profile"))
    elif stage in {"source", "target", "drop"}:
        lines.append(card[stage])
        if stage == "drop":
            sources = list(dict.fromkeys(r["left"] for r in edges))
            listing(
                sources,
                lambda who: menu.row(
                    go(who, "preview", {"value": "drop", "left": who})
                ),
            )
        elif stage == "source":
            listing(people, lambda who: menu.row(go(who, "target", {"left": who})))
        else:
            lines.append(data["left"] + " → …")
            listing(
                [n for n in people if n != data["left"]],
                lambda who: menu.row(go(who, "role", dict(data, right=who))),
            )
    elif stage == "role":
        lines.append(data["left"] + " → " + data["right"])
        for key, name in card["roles"].items():
            menu.row(go(name, "tone", dict(data, role=key, value="add")))
    elif stage == "tone":
        lines.append(
            data["left"] + " → " + data["right"] + " · " + card["roles"][data["role"]]
        )
        for label, tone in zip(card["tone"], (None, -2, 0, 2), strict=True):
            menu.row(
                go(label, "apply", data if tone is None else dict(data, warmth=tone))
            )
    elif stage == "remove":
        listing(
            edges,
            lambda r: menu.row(
                go(
                    r["text"],
                    "preview",
                    {
                        "value": "remove",
                        "left": r["left"],
                        "right": r["right"],
                    },
                )
            ),
        )
    elif stage == "preview":
        affected = [
            r
            for r in edges
            if all(r[k] == data.get(k, r[k]) for k in ("left", "right"))
        ]
        lines.append(card[data["value"]] + f" ({len(affected)})")
        listing(affected, lambda r: lines.append(r["text"]))
        if affected:
            menu.row(go(card["confirm"], "apply", dict(data, confirm=True)))
    if stage != "map":
        menu.row(go(menu.labels["btn_back"], "map"))
    return "\n".join(map(_literal, lines))
