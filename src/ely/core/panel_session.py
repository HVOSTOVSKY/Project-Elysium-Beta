"""Keep the stable panel session ID while isolating each conversation on disk."""

from hashlib import sha256

from .panel_history import MESSAGE_SCOPE_SQL, visible_text
from .temporal import valid_time


def journal_name(session, scope):
    if session != "web-local":
        return session
    return "web-local-" + sha256(scope.encode()).hexdigest()[:24]


def start_key(session, scope):
    return "chat_from:" + journal_name(session, scope) if session == "web-local" else "chat_from"


def start_id(store, session, settings, scope):
    legacy = int(store.user_setting(settings, "chat_from", 0) or 0)
    if session != "web-local":
        return legacy
    return max(legacy, int(store.user_setting(settings, start_key(session, scope), 0) or 0))


def history_rows(store, session, settings, scope, limit, *, with_time=False):
    since = start_id(store, session, settings, scope)
    filtered = session == "web-local"
    aliases = (scope, scope.replace("tg:", "telegram:", 1)) if scope.startswith("tg:") else (scope,)
    predicate = f"AND {MESSAGE_SCOPE_SQL} IN ({','.join('?' * len(aliases))}) " if filtered else ""
    params = (session, since, *aliases, limit) if filtered else (session, since, limit)
    stamp = ", m.ts" if with_time else ""
    return store.db.execute(
        f"SELECT m.role, m.content, m.payload, m.id{stamp} FROM messages m "
        "LEFT JOIN sessions s ON s.id=m.session_id WHERE m.session_id=? "
        "AND m.id>? AND m.role IN ('user','assistant') "
        f"{predicate}ORDER BY m.id DESC LIMIT ?", params).fetchall()


def restore_panel(store, journal, scope):
    """Seed once from visible scoped text. Legacy JSONL has no per-turn ownership."""
    if journal.path.exists():
        return
    rows = history_rows(store, "web-local", "web:local", scope, 80, with_time=True)
    for role, content, payload, _, stamp in reversed(rows):
        if text := visible_text(role, content, payload):
            journal.write("message", t=stamp or 0, message={"role": role, "content": text})


def conversation_turns(store, session, scope, messages, now, *, limit: int = 80):
    """Visible, scoped dialogue in reverse order, before the current request."""
    if session in ("web-local", "web-guest"):
        settings = "web:local" if session == "web-local" else "web:guest"
        rows = history_rows(store, session, settings, scope, limit, with_time=True)
        return [(role, text, valid_time(stamp, now))
                for role, content, raw, _, stamp in rows
                if (text := visible_text(role, content, raw))]
    turns = []
    for message in reversed(messages):
        role, content = message.get("role"), message.get("content")
        if role not in ("user", "assistant") or message.get("tool_calls"):
            continue
        if isinstance(content, list):
            content = " ".join(str(p.get("text") or "") for p in content
                               if isinstance(p, dict) and p.get("type") == "text")
        if isinstance(content, str) and not content.lstrip().startswith("[") and content.strip():
            turns.append((role, content.strip(), valid_time(message.get("t"), now)))
        if len(turns) >= limit:
            break
    return turns
