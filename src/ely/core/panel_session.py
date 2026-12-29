"""Keep the stable panel session ID while isolating each conversation on disk."""

from hashlib import sha256

from .panel_history import MESSAGE_SCOPE_SQL, visible_text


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


def history_rows(store, session, settings, scope, limit):
    since = start_id(store, session, settings, scope)
    filtered = session == "web-local"
    aliases = (scope, scope.replace("tg:", "telegram:", 1)) if scope.startswith("tg:") else (scope,)
    predicate = f"AND {MESSAGE_SCOPE_SQL} IN ({','.join('?' * len(aliases))}) " if filtered else ""
    params = (session, since, *aliases, limit) if filtered else (session, since, limit)
    return store.db.execute(
        "SELECT m.role, m.content, m.payload, m.id FROM messages m "
        "LEFT JOIN sessions s ON s.id=m.session_id WHERE m.session_id=? "
        "AND m.id>? AND m.role IN ('user','assistant') "
        f"{predicate}ORDER BY m.id DESC LIMIT ?", params).fetchall()


def restore_panel(store, journal, scope):
    """Seed once from visible scoped text. Legacy JSONL has no per-turn ownership."""
    if journal.path.exists():
        return
    rows = history_rows(store, "web-local", "web:local", scope, 80)
    for role, content, payload, _ in reversed(rows):
        if text := visible_text(role, content, payload):
            journal.write("message", message={"role": role, "content": text})
