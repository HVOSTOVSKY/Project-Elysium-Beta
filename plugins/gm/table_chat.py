"""Show the player a single table operation before they commit a turn."""

from . import table_tools
from .saving import SaveBusy
from .table import name


def _lines(data, labels, level=0):
    fields = labels["table_fields"]
    indent = "  " * level
    if not isinstance(data, dict):
        yield indent + str(data)
        return
    for key, value in data.items():
        title = fields.get(key, key)
        if isinstance(value, dict) and value:
            yield indent + title
            yield from _lines(value, labels, level + 1)
            continue
        if type(value) is bool:
            value = labels["table_yes" if value else "table_no"]
        elif isinstance(value, list):
            value = ", ".join(map(str, value))
        if value in ("", {}, None):
            value = "—"
        yield f"{indent}• {title} · {value}"


def review_lines(info, title, labels):
    lines = [labels["table_review"], title]
    if "shared_item" in info:
        lines.append(f"{labels['table_shared_item']} · {info['shared_item']}")
    if "rename" in info:
        lines.append(
            f"{labels['table_rename']} · {info['rename']} → {info['args']['name']}"
        )
    lines.extend(_lines(info["args"], labels))
    return lines


def _preview(info, key, title, labels, menu, actor):
    lines = review_lines(info, title, labels)
    token = info["token"]
    if menu:
        buttons = []
        for verb in ("apply", "discard"):
            button = menu.button(
                "table_request", key, [verb, token], caption=labels["table_" + verb]
            )
            buttons.append((*button, actor) if actor else button)
        menu.row(*buttons)
    else:
        lines.extend(
            f"{labels['table_' + verb]} · /gm {verb} {key} {token}"
            for verb in ("apply", "discard")
        )
    return "\n".join(lines)


def run(game, command, labels, menu=None):
    parts = command.split(maxsplit=2)
    if len(parts) < 2:
        return labels["table_help"]
    return perform(game, parts[1], parts[0], parts[2] if len(parts) == 3 else "", labels, menu)


def perform(game, key, verb, arg, labels, menu, *, revision=None, actor=""):
    try:
        if key != name(key, 64):
            return labels["table_invalid"]
        if verb == "table":
            info = table_tools.request(game, key, arg, menu=menu, revision=revision, actor=actor)
        else:
            info = table_tools.review(game, key, verb, arg, menu=menu, actor=actor)
    except SaveBusy:
        return labels["save_busy"]
    except (TypeError, ValueError):
        return labels["table_invalid"]
    if "error" in info:
        return labels.get(info["error"], labels["table_invalid"])
    if info.get("cancelled"):
        return labels["table_cancelled"]
    title = labels["table_actions"][info["tool"]]
    if menu:
        state = game._read(key) or {}
        campaign = state.get("title") or state.get("world")
        if campaign:
            title = f"{campaign} · {title}"
    else:
        title = f"{key} · {title}"
    if "token" in info:
        return _preview(info, key, title, labels, menu, actor)
    return receipt(info, key, title, labels)


def receipt(info, key, title, labels):
    value = info["value"]
    if info["tool"] == "gm_craft":
        value = dict(value)
        for field in ("cast", "open"):
            items = value.pop(field, [])
            if items:
                value[field] = items if len(items) <= 6 else [*items[:6], f"… +{len(items) - 6}"]
    if info["tool"] == "gm_party" and not value.get("awaiting_hero"):
        from ely.conversation import describe

        return describe(value, key, labels, compact=True)
    if "revision" in value and isinstance(value["revision"], int):
        title += f" · {labels['turn']} {value['revision']}"
        value = value.get("result", {k: v for k, v in value.items() if k != "revision"})
    lines = [title]
    if info["tool"] == "gm_body" and "injury_lines" in info:
        lines.append(value["hero"])
        lines.extend(info["injury_lines"][:6])
        value = value["conditions"]
        if not value and info["injury_lines"]:
            return "\n".join(lines)
    if not value:
        lines.append(labels["table_empty"])
    for line in _lines(value, labels):
        if sum(map(len, lines)) + len(lines) + len(line) > 3400:
            lines.append("…")
            break
        lines.append(line)
    return "\n".join(lines)
