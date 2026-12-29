"""Prepare a private, one-use portrait request from a saved character."""

import json
from functools import partial

from ely.core.scope import current_scope


def _allowed(tg, user, scope):
    job = tg.active_turn.get()
    incoming = tg.incoming.get()
    return bool(
        job
        and job.authorized
        and not tg._stopping()
        and not (job.shared or job.own or job.notice or job.moderator)
        and incoming
        and str(incoming[0]) == str(job.chat_id) == user == tg._owner()
        and tg.attachments
        and tg.tg.enabled
        and tg.tg.attachments
        and tg.tg.token
        and tg.bot.token == tg.tg.token
        and scope == f"telegram:{user}" + (f"#t{job.thread}" if job.thread else "")
    )


def _draw(studio, scope, user, frame, allowed, labels):
    if not allowed():
        return labels["stale"]
    receipts = studio.draw_portrait(scope, allowed=allowed, **frame)
    sent = any(
        item.get("scope") == scope and str(item.get("recipient")) == user
        for item in receipts
    )
    return labels["portrait_sent" if sent else "portrait_failed"]


def portrait(menu, gm, key, actor, revision, action, preview):
    labels = menu.labels
    menu.row(menu.button("refresh", key))
    if menu.forum:
        return labels["stale"]
    if action != "portrait":
        if not menu.consume():
            return labels["stale"]
        if action == "cancel_portrait":
            return labels["portrait_cancelled"]
    try:
        with gm.db.transaction("gm.portrait"):
            state = json.loads(gm.actor_state(key, actor))
            if state.get("revision") != revision or state.get("name") != actor:
                return labels["stale"]
            frame = json.loads(gm.gm_portrait(key, actor))
            prompt = frame.get("prompt", "")
    except ValueError:
        return labels["stale"]
    if not prompt or len(prompt) > 3000:
        return labels["portrait_failed"]
    registry = gm.app.registry
    studio = getattr(registry.plugins.get("imagegen"), "instance", None)
    tg = registry.channels["telegram"]
    scope = current_scope()
    allowed = partial(_allowed, tg, menu.user, scope)
    ready = callable(getattr(studio, "draw_portrait", None)) and allowed()
    if action == "draw_portrait":
        if not ready or prompt != preview:
            return labels["stale"]
        menu.after_reply = partial(
            _draw, studio, scope, menu.user, frame, allowed, labels
        )
        return ""
    if ready:
        menu.rows.clear()
        menu.row(
            (*menu.button("draw_portrait", key, prompt, revision), actor),
            menu.button("cancel_portrait", key),
        )
    return prompt + "\n\n" + labels["portrait_confirm" if ready else "portrait_text"]
