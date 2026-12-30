"""Optional private review of lessons, separate from computer and account permissions."""

import re
import uuid

from ely.core.personal import owner_scopes, private_chat


def linked(app):
    chat = private_chat(app, "lesson_chat")
    if not chat:
        return None
    registry = app.registry
    channel = getattr(registry, "channels", {}).get("telegram")
    if channel is getattr(registry.plugins.get("telegram"), "instance", None):
        if getattr(channel, "private_scope_prefix", None) == "tg":
            return "tg:" + chat.removeprefix("telegram:")
    return chat


def scopes(app, scope):
    owners = owner_scopes(app) | {"will"}
    if chat := linked(app):
        owners.add(chat)
    return tuple(sorted(owners)) if scope in owners else (scope,)


def review(memory, scope, lid, accept, source):
    lesson = memory.learning.get(lid)
    if not lesson or lesson["scope"] not in memory.learning_scopes(scope):
        return False
    area = lesson["scope"]
    if not memory.learning.review(lid, area, accept=accept, source=source):
        return False
    app = getattr(memory, "app", None)
    if app is not None:
        app.bus.emit("learning.reviewed", id=lid, scope=area, accepted=accept)
        app.bus.emit(
            "learning.outcome",
            id=f"lesson:{lid}:review",
            scope=area,
            status="validated" if accept else "failed",
            summary="хозяин оценил урок",
        )
    return True


def feedback(memory, scope, turn, result, source):
    """Both command paths must acknowledge only an existing, fully rated turn."""
    from .learning import _IncompleteDecision

    try:
        with memory.learning.db.transaction("оценка уроков в чате"):
            if not memory.learning.db.execute(
                "SELECT 1 FROM learning_applications WHERE scope=? AND turn_id=?", (scope, turn)
            ).fetchone():
                return False
            memory.learning.feedback(scope, turn, helped=result == "helped", source=source)
            return True
    except _IncompleteDecision:
        return False


def command(memory, scope, body, labels, *, local):
    if not (local and scope == "default") and (local or scope != linked(memory.app)):
        return labels["denied"]
    areas = memory.learning_scopes(scope)
    body = body.strip() or "list"
    if match := re.fullmatch(r"list(?: ([1-9][0-9]{0,5}))?", body):
        page = int(match[1] or 1)
        marks = ",".join("?" for _ in areas)
        rows = list(
            memory.learning.db.execute(
                f"""SELECT id,status,trigger,rule FROM learning_lessons WHERE scope IN ({marks})
                AND status IN ('candidate','validated')
                ORDER BY status,updated DESC,id DESC LIMIT 6 OFFSET ?""",
                (*areas, (page - 1) * 5),
            )
        )
        if not rows:
            return labels["lesson_empty"]
        out = [labels["lesson_help"]]
        for lid, status, trigger, rule in rows[:5]:
            out.append(
                f"#{lid} · {labels['lesson_' + status]}\n{trigger[:100]}\n{rule[:240]}"
            )
        if len(rows) > 5:
            out.append(f"/lesson list {page + 1}")
        return "\n\n".join(out)
    source = f"{scope}:command:{uuid.uuid4().hex}"
    if match := re.fullmatch(r"(show|accept|reject) ([1-9][0-9]{0,17})", body):
        op, lid = match[1], int(match[2])
        if op == "show":
            row = memory.learning.get(lid)
            if (
                row
                and row["scope"] in areas
                and row["status"] in ("candidate", "validated")
            ):
                return "\n\n".join(
                    x
                    for x in (
                        f"#{lid} · {labels['lesson_' + row['status']]}",
                        row["trigger"],
                        row["rule"],
                        row["limits"],
                    )
                    if x
                )
        elif review(memory, scope, lid, op == "accept", source):
            return labels["lesson_saved"]
        return labels["lesson_missing"]
    if match := re.fullmatch(r"feedback (\S{1,128}) (helped|failed)", body):
        if feedback(memory, scope, match[1], match[2], source):
            return labels["lesson_saved"]
        return labels["lesson_missing"]
    return labels["lesson_help"]
