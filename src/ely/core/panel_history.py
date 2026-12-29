"""Per-turn ownership, checkpoints and visible messages of the local panel."""

import copy
import json
from contextlib import contextmanager
from contextvars import ContextVar

_submission: ContextVar[tuple[str, str] | None] = ContextVar("panel_submission", default=None)


@contextmanager
def submitted_input(session, request_id):
    """Associate only the first persisted input with its caller's request."""
    token = _submission.set((session, request_id))
    try:
        yield
    finally:
        _submission.reset(token)


def submitted_message_id(db, session, request_id):
    """Look up recent confirmations within a single conversation."""
    if not request_id or session == "web-local":
        return None
    rows = db.execute(
        "SELECT id,payload FROM messages WHERE session_id=? AND role='user' "
        "ORDER BY id DESC LIMIT 64", (session,))
    for identity, raw in rows:
        if not raw:
            continue
        try:
            payload = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if isinstance(payload, dict) and payload.get("request_id") == request_id:
            return identity
    return None


PANEL_MARK = "web-local|"
# Only the owner panel can change memory scopes within one journal.
MESSAGE_SCOPE_SQL = """COALESCE(
    CASE WHEN m.session_id='web-local' AND json_valid(m.payload)
         THEN NULLIF(json_extract(m.payload,'$.history_scope'),'') END,
    s.scope)"""


def pending_turns(db, excluded):
    service = ",".join("?" * len(excluded))
    return db.execute(
        "WITH turns AS (SELECT m.session_id AS sid, m.id, m.ts, "
        f"{MESSAGE_SCOPE_SQL} AS owner FROM messages m "
        "LEFT JOIN sessions s ON s.id=m.session_id "
        "WHERE m.role IN ('user','assistant') AND m.content!='' "
        "AND m.content NOT LIKE '[Служебно%'), "
        "streams AS (SELECT *, CASE WHEN sid='web-local' THEN ? || owner "
        "ELSE sid END AS checkpoint FROM turns) "
        "SELECT checkpoint AS session_id, COUNT(*) n, MAX(id) last_id, MAX(ts) last_ts "
        "FROM streams LEFT JOIN digest_marks d ON d.session_id=checkpoint "
        "LEFT JOIN digest_marks prior ON prior.session_id=sid AND sid='web-local' "
        "WHERE id>COALESCE(d.last_msg_id,prior.last_msg_id,0) "
        f"AND COALESCE(owner,'') NOT IN ({service}) "
        "GROUP BY checkpoint ORDER BY MAX(id) DESC",
        (PANEL_MARK, *sorted(excluded))).fetchall()


def legacy_turns(db, after: int, until: int):
    return db.execute(
        f"SELECT {MESSAGE_SCOPE_SQL} AS owner, MAX(m.id) AS last_id "
        "FROM messages m JOIN sessions s ON s.id=m.session_id "
        "WHERE m.session_id='web-local' AND m.id>? AND m.id<=? "
        "AND m.role IN ('user','assistant') GROUP BY owner",
        (after, until)).fetchall()


def visible_text(role: str, content: str | None, raw: str | None) -> str:
    text = (content or "").strip()
    try:
        payload = json.loads(raw or "{}")
    except (TypeError, ValueError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    if not text or text.startswith("[Служебно") or text.endswith("ответа не было]"):
        return ""
    if role == "assistant" and payload.get("tool_calls"):
        return ""
    if role == "user" and not payload.get("original_input"):
        while text.startswith("[") and "]\n" in text:
            text = text.split("]\n", 1)[1].lstrip()
        if text.startswith("["):
            return ""
    return text


def record_turn(store, journal, session, scope, message, content_text, marker, original, redact, *, journal_only=False):
    """Keep tool context for recovery, original input for conversation history and no image bytes."""
    persisted = copy.deepcopy(message)
    text, had_images = content_text(persisted.get("content"))
    if had_images:
        text = (text + "\n\n[Изображение было в оборванной сессии, но "
                "его содержимое сейчас недоступно. Не описывай его и прямо "
                "скажи, что не видишь картинку.]").strip()
        persisted["content"] = text
    journal.write("message", message=persisted)
    # None is an ordinary message. An empty marker denotes suppressed work progress.
    if journal_only or marker == {} or message["role"] not in ("user", "assistant") or not text:
        return
    payload = {}
    if persisted.get("tool_calls"):
        payload["tool_calls"] = persisted["tool_calls"]
    if marker:
        payload["work_progress"] = marker
    if session == "web-local":
        payload["history_scope"] = scope
    if original is not None and (session == "web-local" or not had_images):
        text = redact(original) if redact else original
        payload["original_input"] = True
    pending = _submission.get()
    if (pending and pending[0] == session and session != "web-local" and
            original is not None and message["role"] == "user"):
        payload["request_id"] = pending[1]
    store.log(session, message["role"], text, payload=payload or None)
    if "request_id" in payload:
        _submission.set(None)
