"""Serve the same table decisions in the Mini App and the local party sheet."""

from . import craft, drafts, table_chat, table_tools
from .table import name, require


def _preview(info, labels):
    title = labels["table_actions"][info["tool"]]
    lines = table_chat.review_lines(info, title, labels)
    return {"summary": "\n".join(lines), "token": info["token"]}


def guide(state, labels, actor=""):
    title = labels["table_actions"]["gm_craft"]
    value = craft.guide(state, labels["craft"], actor)
    info = {"tool": "gm_craft", "value": value}
    return table_chat.receipt(info, "", title, labels)


def card(game, key, state, labels):
    if state.get("awaiting_hero") or state.get("ended"):
        return {}
    book = {
        k: labels[k]
        for k in (
            "btn_ask",
            "btn_table",
            "ask_scene",
            "table_scene",
            "table_apply",
            "table_discard",
        )
    }
    title, *lines = guide(state, labels).splitlines()
    book["guide"] = {"title": title, "lines": lines}
    book["stamp"] = str(state.get("created_at", 0))
    if info := table_tools.pending(game, key, state, state["name"]):
        book["pending"] = _preview(info, labels)
    return book


def act(game, key, data, labels):
    require(key == name(key, 64))
    actor = name(data.get("hero"), 80)
    revision = data.get("revision")
    require(type(revision) is int and actor == data["hero"] and actor)
    focus = drafts.PanelFocus(key, actor, revision, data.get("stamp"))
    action = data["action"]
    if action in ("table_ask", "table_propose"):
        message = name(data.get("text"), 1200)
        require(message)
        if action == "table_ask":
            info = game.ask_party(
                key, message, revision=revision, actor=actor, menu=focus
            )
            if "narration" in info:
                return {"result": info["narration"], "revision": revision}
        else:
            info = table_tools.request(
                game, key, message, revision=revision, actor=actor, menu=focus
            )
    else:
        verb = {"table_accept": "apply", "table_cancel": "discard"}[action]
        token = name(data.get("token"), 64)
        info = table_tools.review(game, key, verb, token, actor=actor, menu=focus)
    if "error" in info:
        raise ValueError(labels.get(info["error"], labels["table_invalid"]))
    if info.get("cancelled"):
        return {"result": labels["table_cancelled"], "revision": revision}
    if "token" in info:
        return {"pending": _preview(info, labels), "revision": revision}
    title = labels["table_actions"][info["tool"]]
    result = {
        "result": table_chat.receipt(info, key, title, labels),
        "revision": info["value"]["revision"] if action == "table_accept" else revision,
    }
    if "selected" in info:
        result["selected"] = info["selected"]
    return result
