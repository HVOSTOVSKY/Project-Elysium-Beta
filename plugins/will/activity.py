"""Owner presence and private material for autonomous activity."""

from ely.core.panel_session import start_id
from ely.core.personal import owner_chat_id, pinned_chat
from ely.core.scope import current_role, current_scope
from ely.core.store import GAME_MARK

_GAME = f"%{GAME_MARK}%"


def _work_chat(will):
    channel = will._tg()
    queue = getattr(channel, "work_queue", None)
    chat = owner_chat_id(channel)
    if (
        chat and queue and queue.work_allowed(str(chat))
        and queue.recipient_allowed(str(chat))
        and queue.transport.token == channel.tg.token
    ):
        return str(chat), queue.work_session(str(chat)), queue
    return None, None, None


def personal_turn(will, event):
    if event.get("role", current_role()) != "admin":
        return False
    scope = event.get("scope", current_scope())
    if scope in will.owner_scopes():
        return True
    room, session, queue = _work_chat(will)
    if not room:
        return False
    if scope == f"telegram:{room}":
        return session == event.get("session")
    panel = will._web()
    return bool(
        scope == f"tg:{room}"
        and panel
        and event.get("session") == panel.WEB_SESSION
        and queue.panel_link(room)
    )


def has_sessions(db):
    return bool(db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='sessions'"
    ).fetchone())


def shared_panel(will):
    room, _, queue = _work_chat(will)
    if room and queue.panel_link(room):
        return f"tg:{room}"
    return None


def study_link(will) -> tuple[str, str, str] | None:
    """Bind private study to the current owner, desktop session and link revision."""
    channels = getattr(will.app.registry, "channels", {})
    panel = channels.get("local_web")
    if (not panel or panel is not will._web() or not getattr(panel, "enabled", False)
            or getattr(panel, "role", None) != "admin"
            or getattr(panel, "WEB_SESSION", None) != "web-local"
            or channels.get("telegram") is not will._tg()):
        return None
    epoch = panel.mirror_epoch()
    scope = shared_panel(will)
    if scope and panel.owner_scope() == scope and epoch == panel.mirror_epoch():
        return scope, panel.WEB_SESSION, epoch
    return None


def mood_scope(will):
    """Read only the effective linked owner mood, without migrating other chats."""
    scope = shared_panel(will)
    if not scope:
        return "default"
    channel = will._tg()
    if getattr(will.app.registry, "channels", {}).get("telegram") is not channel:
        return "default"
    pinned = pinned_chat(channel, "mood_chat")
    return pinned if pinned == scope.replace("tg:", "telegram:", 1) else "default"


def owner_messages(scopes, shared=None):
    """Use the binding at the time of each panel turn, falling back to legacy sessions."""
    marks = ",".join("?" for _ in scopes) or "NULL"
    panel = list(scopes)
    if shared:
        # The explicit --current migration stored the long form in legacy sessions.
        panel = [shared, shared.replace("tg:", "telegram:", 1)]
    choices = ",".join("?" for _ in panel) or "NULL"
    return (
        "messages m JOIN sessions s ON s.id=m.session_id WHERE ("
        f"(m.session_id!='web-local' AND s.scope IN ({marks})) OR "
        "(m.session_id='web-local' AND COALESCE("
        "CASE WHEN json_valid(m.payload) THEN json_extract(m.payload,'$.history_scope') END,"
        f"s.scope) IN ({choices})))",
        (*scopes, *panel),
    )


def _local_messages(will):
    db = will.app.store.db
    if not has_sessions(db):
        # Older local logs had no scope column. Never infer ownership of remote IDs.
        return "messages m WHERE m.session_id IN ('default','web-local')", ()
    return owner_messages(will.owner_scopes(), shared_panel(will))


def presence(will):
    db = will.app.store.db
    if not has_sessions(db):
        # A legacy game can delay a notification without identifying the player.
        owner, game = db.execute(
            "SELECT MAX(CASE WHEN session_id IN ('default','web-local') THEN ts END), "
            "MAX(CASE WHEN session_id LIKE ? THEN ts END) FROM messages "
            "WHERE role='user' AND content NOT LIKE '[%'", (_GAME,),
        ).fetchone()
        return float(owner or 0), float(game or 0)
    source, args = _local_messages(will)
    owner, game = db.execute(
        f"SELECT MAX(m.ts), MAX(CASE WHEN m.session_id LIKE ? THEN m.ts END) FROM {source} "
        "AND m.role='user' AND m.content NOT LIKE '[%'",
        (_GAME, *args),
    ).fetchone()
    owner, game = float(owner or 0), float(game or 0)
    room, session, _ = _work_chat(will)
    if room:
        latest = db.execute(
            "SELECT MAX(m.ts) FROM messages m JOIN sessions s ON s.id=m.session_id "
            "WHERE s.scope=? AND s.id=? AND m.role='user' AND m.content NOT LIKE '[%'",
            (f"telegram:{room}", session),
        ).fetchone()[0]
        owner = max(owner, float(latest or 0))
    scopes = list(will.owner_scopes())
    if room:
        scopes.append(f"telegram:{room}")
    if scopes and db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='gm_activity'"
    ).fetchone():
        marks = ",".join("?" for _ in scopes)
        last = db.execute(
            f"SELECT MAX(ts) FROM gm_activity WHERE scope IN ({marks})", scopes
        ).fetchone()[0]
        game = max(game, float(last or 0))
    return max(owner, game), game


def recent_topics(will):
    store = will.app.store
    if has_sessions(store.db):
        linked = shared_panel(will)
        source, args = owner_messages(will.owner_scopes(), linked)
        since = start_id(store, "web-local", "web:local", linked or "web:local")
    else:
        source, args = _local_messages(will)
        since = 0
    return store.db.execute(
        f"SELECT m.content,m.ts FROM {source} AND m.role='user' "
        "AND (m.session_id!='web-local' OR m.id>?) "
        "AND m.session_id NOT LIKE ? AND m.content NOT LIKE '[%' ORDER BY m.id DESC LIMIT 30",
        (*args, since, _GAME),
    ).fetchall()


def memory(will, before):
    scopes = will.owner_scopes()
    marks = ",".join("?" for _ in scopes)
    linked = shared_panel(will)
    return will.app.store.db.execute(
        "SELECT title,why,created FROM episodes WHERE sentiment='positive' "
        f"AND (scope IN ({marks}) OR (session_id='web-local' AND scope=?)) "
        "AND session_id NOT LIKE ? AND created < ? ORDER BY RANDOM() LIMIT 1",
        (*scopes, linked, _GAME, before),
    ).fetchone()
