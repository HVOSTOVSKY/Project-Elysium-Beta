"""Store memory and conversations in one SQLite database with FTS5 search."""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ely.core.causality import CAUSAL_SCHEMA
from ely.core.panel_history import MESSAGE_SCOPE_SQL
from ely.core.scope import current_scope
from ely.core.sqlite_store import SQLiteConnection

SCHEMA = """
CREATE TABLE IF NOT EXISTS facts (
    id INTEGER PRIMARY KEY,
    scope TEXT NOT NULL DEFAULT 'default',
    text TEXT NOT NULL,
    tags TEXT DEFAULT '',
    created REAL, updated REAL, hits INTEGER DEFAULT 0,
    UNIQUE(scope, text)
);
CREATE TABLE IF NOT EXISTS users (
    scope TEXT PRIMARY KEY,
    label TEXT DEFAULT '',
    name TEXT DEFAULT '',
    gender TEXT DEFAULT 'unknown',
    address TEXT DEFAULT '',
    summary TEXT DEFAULT '',
    trusted INTEGER DEFAULT 0,
    settings TEXT DEFAULT '{}',
    created REAL, last_seen REAL, turns INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY, title TEXT, source TEXT,
    scope TEXT DEFAULT 'default',
    created REAL, updated REAL
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY,
    session_id TEXT NOT NULL, role TEXT, content TEXT,
    tool_name TEXT, payload TEXT, ts REAL
);
CREATE INDEX IF NOT EXISTS idx_msg_session ON messages(session_id, id);
CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
    content, session_id UNINDEXED, content=messages, content_rowid=id
);
CREATE TRIGGER IF NOT EXISTS msg_ai AFTER INSERT ON messages BEGIN
    INSERT INTO messages_fts(rowid, content, session_id)
    VALUES (new.id, new.content, new.session_id);
END;
CREATE TRIGGER IF NOT EXISTS msg_ad AFTER DELETE ON messages BEGIN
    INSERT INTO messages_fts(messages_fts, rowid, content, session_id)
    VALUES ('delete', old.id, old.content, old.session_id);
END;
CREATE TRIGGER IF NOT EXISTS msg_au AFTER UPDATE ON messages BEGIN
    INSERT INTO messages_fts(messages_fts, rowid, content, session_id)
    VALUES ('delete', old.id, old.content, old.session_id);
    INSERT INTO messages_fts(rowid, content, session_id)
    VALUES (new.id, new.content, new.session_id);
END;
CREATE TABLE IF NOT EXISTS kb_docs (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    sources TEXT DEFAULT '',
    tags TEXT DEFAULT '',
    status TEXT DEFAULT 'draft',
    score REAL DEFAULT 0,
    created REAL, updated REAL, hits INTEGER DEFAULT 0
);
CREATE VIRTUAL TABLE IF NOT EXISTS kb_fts USING fts5(
    title, summary, tags, content=kb_docs, content_rowid=id
);
CREATE TRIGGER IF NOT EXISTS kb_ai AFTER INSERT ON kb_docs BEGIN
    INSERT INTO kb_fts(rowid, title, summary, tags)
    VALUES (new.id, new.title, new.summary, new.tags);
END;
CREATE TRIGGER IF NOT EXISTS kb_au AFTER UPDATE ON kb_docs BEGIN
    INSERT INTO kb_fts(kb_fts, rowid, title, summary, tags)
    VALUES ('delete', old.id, old.title, old.summary, old.tags);
    INSERT INTO kb_fts(rowid, title, summary, tags)
    VALUES (new.id, new.title, new.summary, new.tags);
END;
CREATE TRIGGER IF NOT EXISTS kb_ad AFTER DELETE ON kb_docs BEGIN
    INSERT INTO kb_fts(kb_fts, rowid, title, summary, tags)
    VALUES ('delete', old.id, old.title, old.summary, old.tags);
END;
CREATE TABLE IF NOT EXISTS model_swaps (
    id INTEGER PRIMARY KEY, profile TEXT, seconds REAL, ok INTEGER, ts REAL
);
CREATE TABLE IF NOT EXISTS mood (
    scope TEXT PRIMARY KEY,
    valence REAL DEFAULT 0, arousal REAL DEFAULT 0, energy REAL DEFAULT 0,
    updated REAL, note TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS habit_candidates (
    id INTEGER PRIMARY KEY,
    scope TEXT NOT NULL DEFAULT 'default',
    topic TEXT NOT NULL, weekday INTEGER NOT NULL,
    episode_ids TEXT DEFAULT '[]',
    count INTEGER DEFAULT 0, span_days REAL DEFAULT 0,
    confidence REAL DEFAULT 0, mean_hour REAL DEFAULT -1,
    status TEXT DEFAULT 'candidate',
    confirmed_at REAL DEFAULT 0,
    prepared_at REAL DEFAULT 0,
    prepared TEXT DEFAULT '',
    first_seen REAL DEFAULT 0, updated REAL DEFAULT 0,
    UNIQUE(scope, topic, weekday)
);
CREATE TABLE IF NOT EXISTS traits (
    id INTEGER PRIMARY KEY,
    scope TEXT NOT NULL DEFAULT 'default',
    kind TEXT DEFAULT 'preference',
    text TEXT NOT NULL,
    origin TEXT DEFAULT '',
    episode_id INTEGER DEFAULT 0,
    source TEXT DEFAULT 'self',
    status TEXT DEFAULT 'active',
    created REAL, retired_at REAL DEFAULT 0,
    updated REAL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS episode_links (
    a INTEGER NOT NULL, b INTEGER NOT NULL,
    why TEXT DEFAULT '',
    score REAL DEFAULT 0,
    updated REAL,
    PRIMARY KEY (a, b)
);
CREATE TABLE IF NOT EXISTS digest_marks (
    session_id TEXT PRIMARY KEY,
    last_msg_id INTEGER DEFAULT 0,
    outcome TEXT DEFAULT '',
    updated REAL
);
CREATE TABLE IF NOT EXISTS episodes (
    id INTEGER PRIMARY KEY,
    session_id TEXT, scope TEXT DEFAULT 'default',
    title TEXT, summary TEXT,
    sentiment TEXT DEFAULT 'neutral',
    outcome TEXT DEFAULT '',
    turns INTEGER DEFAULT 0, created REAL,
    why TEXT DEFAULT '', mood TEXT DEFAULT '', rule TEXT DEFAULT '', confidence REAL DEFAULT 0
);
CREATE VIRTUAL TABLE IF NOT EXISTS episodes_fts USING fts5(
    title, summary, outcome, content=episodes, content_rowid=id
);
CREATE TRIGGER IF NOT EXISTS ep_ai AFTER INSERT ON episodes BEGIN
    INSERT INTO episodes_fts(rowid, title, summary, outcome)
    VALUES (new.id, new.title, new.summary, new.outcome);
END;
CREATE TRIGGER IF NOT EXISTS ep_ad AFTER DELETE ON episodes BEGIN
    INSERT INTO episodes_fts(episodes_fts, rowid, title, summary, outcome)
    VALUES ('delete', old.id, old.title, old.summary, old.outcome);
END;
CREATE TRIGGER IF NOT EXISTS ep_au AFTER UPDATE ON episodes BEGIN
    INSERT INTO episodes_fts(episodes_fts, rowid, title, summary, outcome)
    VALUES ('delete', old.id, old.title, old.summary, old.outcome);
    INSERT INTO episodes_fts(rowid, title, summary, outcome)
    VALUES (new.id, new.title, new.summary, new.outcome);
END;
CREATE TABLE IF NOT EXISTS scenes (
    id INTEGER PRIMARY KEY, scope TEXT NOT NULL DEFAULT 'default',
    topic TEXT NOT NULL, summary TEXT NOT NULL, outcome TEXT DEFAULT '',
    period_start REAL, period_end REAL, episode_ids TEXT DEFAULT '', created REAL
);
CREATE VIRTUAL TABLE IF NOT EXISTS scenes_fts USING fts5(
    topic, summary, outcome, content=scenes, content_rowid=id
);
CREATE TRIGGER IF NOT EXISTS scene_ai AFTER INSERT ON scenes BEGIN
    INSERT INTO scenes_fts(rowid, topic, summary, outcome)
    VALUES (new.id, new.topic, new.summary, new.outcome);
END;
CREATE TRIGGER IF NOT EXISTS scene_ad AFTER DELETE ON scenes BEGIN
    INSERT INTO scenes_fts(scenes_fts, rowid, topic, summary, outcome)
    VALUES ('delete', old.id, old.topic, old.summary, old.outcome);
END;
CREATE TRIGGER IF NOT EXISTS scene_au AFTER UPDATE ON scenes BEGIN
    INSERT INTO scenes_fts(scenes_fts, rowid, topic, summary, outcome)
    VALUES ('delete', old.id, old.topic, old.summary, old.outcome);
    INSERT INTO scenes_fts(rowid, topic, summary, outcome)
    VALUES (new.id, new.topic, new.summary, new.outcome);
END;
CREATE TABLE IF NOT EXISTS personas (
    scope TEXT PRIMARY KEY, text TEXT NOT NULL DEFAULT '', manual INTEGER DEFAULT 0,
    source_count INTEGER DEFAULT 0, updated REAL
);
CREATE TABLE IF NOT EXISTS fact_candidates (
    id INTEGER PRIMARY KEY,
    scope TEXT DEFAULT 'default', text TEXT NOT NULL,
    source_session TEXT, confidence REAL DEFAULT 0.5,
    status TEXT DEFAULT 'pending',
    created REAL,
    UNIQUE(scope, text)
);
CREATE TABLE IF NOT EXISTS skill_usage (
    name TEXT PRIMARY KEY, loads INTEGER DEFAULT 0, last REAL
);
CREATE TABLE IF NOT EXISTS access_requests (
    chat_id TEXT PRIMARY KEY,
    label TEXT DEFAULT '',
    note TEXT DEFAULT '',
    status TEXT DEFAULT 'pending',
    created REAL, decided REAL
);
CREATE TABLE IF NOT EXISTS goals (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL, scope TEXT DEFAULT 'default',
    status TEXT DEFAULT 'active',
    budget_steps INTEGER DEFAULT 20,
    spent_steps INTEGER DEFAULT 0,
    failures INTEGER DEFAULT 0,
    note TEXT DEFAULT '',
    plan_path TEXT DEFAULT '', done_when TEXT DEFAULT '',
    created REAL, updated REAL
);
CREATE TABLE IF NOT EXISTS goal_steps (
    id INTEGER PRIMARY KEY,
    goal_id INTEGER NOT NULL, n INTEGER,
    text TEXT NOT NULL, check_text TEXT DEFAULT '',
    status TEXT DEFAULT 'todo',
    note TEXT DEFAULT '', ts REAL
);
CREATE TABLE IF NOT EXISTS briefings (
    chat_id TEXT PRIMARY KEY,
    enabled INTEGER DEFAULT 1,
    deliver_at TEXT DEFAULT '07:00',
    prepare_min INTEGER DEFAULT 60,
    city TEXT DEFAULT '',
    topics TEXT DEFAULT '',
    last_sent TEXT DEFAULT '',
    updated REAL
);
CREATE TABLE IF NOT EXISTS briefing_queue (
    id INTEGER PRIMARY KEY,
    chat_id TEXT NOT NULL, text TEXT NOT NULL,
    deliver_ts REAL, sent INTEGER DEFAULT 0, created REAL
);
CREATE TABLE IF NOT EXISTS daily_items (
    id INTEGER PRIMARY KEY,
    scope TEXT NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL,
    due REAL DEFAULT 0, status TEXT DEFAULT 'pending',
    created REAL, notified REAL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_daily_due ON daily_items(status, due);
CREATE TABLE IF NOT EXISTS daily_deliveries (
    scope TEXT NOT NULL, kind TEXT NOT NULL, day TEXT NOT NULL, sent REAL,
    UNIQUE(scope, kind, day)
);
"""


@dataclass
class Fact:
    id: int
    text: str
    tags: str
    scope: str = "default"
    created: float = 0.0
    updated: float = 0.0
    expires: float = 0.0
    last_used: float = 0.0


def fts_query(text: str, stem: int = 6) -> str:

    from .morph import is_stopword, search_prefixes

    raw = re.findall(r"[\w]{2,}", text.lower().replace("ё", "е"), re.UNICODE)
    words = [w for w in raw if not is_stopword(w)] or raw
    if not words:
        return ""
    parts: list[str] = []
    for word in words[:8]:
        if re.fullmatch(r"[а-я]+", word):
            bases = search_prefixes(word)
        else:
            bases = [word if len(word) <= stem else word[:stem]]
        for base in bases:
            token = f"{base}*"
            if token not in parts:
                parts.append(token)
    return " OR ".join(parts)


GAME_MARK = "-игра-"


def is_game_session(session_id: str) -> bool:

    return GAME_MARK in str(session_id or "")


_log = logging.getLogger("ely.store")


SLOW_LOCK = 3.0


class _LockedConnection(SQLiteConnection):
    def __init__(self, conn: sqlite3.Connection):
        super().__init__(conn, slow_lock=SLOW_LOCK)


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path, check_same_thread=False)
        conn.row_factory = sqlite3.Row


        for pragma in ("PRAGMA journal_mode=WAL", "PRAGMA busy_timeout=5000"):
            try:
                conn.execute(pragma)
            except sqlite3.Error as error:
                _log.warning("sqlite: %s не принят: %s", pragma, error)
        self.db = _LockedConnection(conn)
        self.db.executescript(SCHEMA)
        self.db.executescript(CAUSAL_SCHEMA)
        self._migrate()
        self.db.commit()


    SCHEMA_VERSION = 10

    def _migrate(self) -> None:

        try:
            row = self.db.execute("PRAGMA user_version").fetchone()
            have = int(row[0]) if row else 0
        except (TypeError, ValueError, IndexError):
            have = 0
        for table, column, ddl in (
            ("facts", "scope",
             "ALTER TABLE facts ADD COLUMN scope TEXT NOT NULL DEFAULT 'default'"),
            ("sessions", "scope",
             "ALTER TABLE sessions ADD COLUMN scope TEXT DEFAULT 'default'"),
            ("users", "name",
             "ALTER TABLE users ADD COLUMN name TEXT DEFAULT ''"),
            ("users", "gender",
             "ALTER TABLE users ADD COLUMN gender TEXT DEFAULT 'unknown'"),
            ("users", "address",
             "ALTER TABLE users ADD COLUMN address TEXT DEFAULT ''"),
            ("users", "summary",
             "ALTER TABLE users ADD COLUMN summary TEXT DEFAULT ''"),
            ("goals", "plan_path",
             "ALTER TABLE goals ADD COLUMN plan_path TEXT DEFAULT ''"),
            ("goals", "done_when",
             "ALTER TABLE goals ADD COLUMN done_when TEXT DEFAULT ''"),


            ("facts", "pinned",
             "ALTER TABLE facts ADD COLUMN pinned INTEGER DEFAULT 0"),


            ("facts", "expires",
             "ALTER TABLE facts ADD COLUMN expires REAL DEFAULT 0"),
            ("facts", "last_used",
             "ALTER TABLE facts ADD COLUMN last_used REAL DEFAULT 0"),


            ("episodes", "why", "ALTER TABLE episodes ADD COLUMN why TEXT DEFAULT ''"), ("episodes", "mood", "ALTER TABLE episodes ADD COLUMN mood TEXT DEFAULT ''"), ("episodes", "rule", "ALTER TABLE episodes ADD COLUMN rule TEXT DEFAULT ''"), ("episodes", "confidence", "ALTER TABLE episodes ADD COLUMN confidence REAL DEFAULT 0"), ("causal_episodes", "feeling", "ALTER TABLE causal_episodes ADD COLUMN feeling TEXT NOT NULL DEFAULT ''"), ("causal_episodes", "meaning", "ALTER TABLE causal_episodes ADD COLUMN meaning TEXT NOT NULL DEFAULT ''"),
        ):
            cols = {r["name"] for r in self.db.execute(f"PRAGMA table_info({table})")}
            if column not in cols:
                self.db.execute(ddl)
        if have < self.SCHEMA_VERSION:
            self.db.execute(f"PRAGMA user_version = {self.SCHEMA_VERSION}")
            if have:
                _log.info("схема ely.db: %s → %s", have, self.SCHEMA_VERSION)


    SAME_FACT = 0.8
    SIMILAR_FACT = 0.4

    def remember_fact(self, text: str, scope: str = "default", tags: str = "",
                      expires: float = 0.0) -> dict:

        from .morph import similarity

        text = " ".join(str(text or "").split())
        if not text:
            return {"status": "empty", "id": 0, "text": "", "similar": []}
        now = time.time()
        with self.db.transaction():
            same = self.db.execute(
                "SELECT id FROM facts WHERE scope=? AND lower(text)=lower(?)",
                (scope, text)).fetchone()
            if same:
                return {"status": "exists", "id": int(same["id"]), "text": text,
                        "similar": []}
            best: tuple[float, Any] | None = None
            similar: list[Fact] = []
            for row in self.db.execute(
                    "SELECT id, scope, text, tags FROM facts WHERE scope=? "
                    "AND (expires IS NULL OR expires=0 OR expires>?)",
                    (scope, now)).fetchall():
                score = similarity(text, row["text"])
                if score >= self.SAME_FACT and (best is None or score > best[0]):
                    best = (score, row)
                elif score >= self.SIMILAR_FACT:
                    similar.append(Fact(row["id"], row["text"], row["tags"],
                                        row["scope"]))
            if best is not None:
                row = best[1]


                keep = text if len(text) > len(row["text"]) else row["text"]
                try:
                    self.db.execute(
                        "UPDATE facts SET text=?, updated=?, expires=? WHERE id=?",
                        (keep, now, float(expires or 0), row["id"]))
                except sqlite3.IntegrityError:
                    keep = row["text"]
                return {"status": "refined" if keep != row["text"] else "exists",
                        "id": int(row["id"]), "text": keep, "similar": []}
            try:
                cur = self.db.execute(
                    "INSERT INTO facts(scope, text, tags, created, updated, expires) "
                    "VALUES (?,?,?,?,?,?)",
                    (scope, text, tags, now, now, float(expires or 0)))
            except sqlite3.IntegrityError:
                return {"status": "exists", "id": 0, "text": text, "similar": []}
            return {"status": "added", "id": int(cur.lastrowid), "text": text,
                    "similar": similar[:3]}

    def add_fact(self, text: str, tags: str = "", scope: str = "default",
                 expires: float = 0.0) -> str:
        result = self.remember_fact(text, scope=scope, tags=tags, expires=expires)
        status = result["status"]
        if status == "empty":
            return "пустой факт"
        if status == "exists":
            return "такой факт уже есть"
        if status == "refined":
            return f"уточнено #{result['id']}: {result['text']}"
        line = f"записано: {result['text']}"
        if result["similar"]:
            line += ("\nПохожие уже есть — проверь, не устарели ли: "
                     + "; ".join(f"#{f.id} «{f.text}»" for f in result["similar"])
                     + ". Устаревший убери через forget или замени "
                       "remember(текст, replace=номер).")
        return line

    def fact(self, fact_id: int) -> Fact | None:
        row = self.db.execute("SELECT id, scope, text, tags FROM facts WHERE id=?",
                              (int(fact_id),)).fetchone()
        return Fact(row["id"], row["text"], row["tags"], row["scope"]) if row else None

    def fact_in_scope(self, fact_id: int, scope: str,
                      include_global: bool = False) -> bool:

        fact = self.fact(fact_id)
        if fact is None:
            return False
        return fact.scope == scope or (include_global and fact.scope == "default")

    def update_fact(self, fact_id: int, text: str) -> str:
        text = " ".join(str(text or "").split())
        if not text:
            return "пустой факт"
        try:
            cur = self.db.execute("UPDATE facts SET text=?, updated=? WHERE id=?",
                                  (text, time.time(), fact_id))
        except sqlite3.IntegrityError:
            return "такой факт уже есть — старый можно просто удалить"
        self.db.commit()
        return "обновлено" if cur.rowcount else f"нет факта #{fact_id}"

    def delete_fact(self, fact_id: int) -> str:
        cur = self.db.execute("DELETE FROM facts WHERE id=?", (fact_id,))
        self.db.commit()
        return "удалено" if cur.rowcount else f"нет факта #{fact_id}"

    def pin_fact(self, fact_id: int, pinned: bool = True) -> str:
        cur = self.db.execute("UPDATE facts SET pinned=? WHERE id=?",
                              (int(bool(pinned)), int(fact_id)))
        self.db.commit()
        if not cur.rowcount:
            return f"нет факта #{fact_id}"
        return "закреплено" if pinned else "откреплено"

    def touch_facts(self, ids: list[int]) -> None:

        if not ids:
            return
        now = time.time()
        marks = ",".join("?" * len(ids))
        self.db.execute(f"UPDATE facts SET hits=hits+1, last_used=? "
                        f"WHERE id IN ({marks})", (now, *[int(i) for i in ids]))
        self.db.commit()

    def facts(self, limit: int = 200, scope: str = "default",
              include_global: bool = False) -> list[Fact]:

        scopes = [scope] + (["default"] if include_global and scope != "default" else [])
        marks = ",".join("?" * len(scopes))
        rows = self.db.execute(
            f"SELECT id, scope, text, tags, created, updated, expires, last_used "
            f"FROM facts WHERE scope IN ({marks}) AND (expires IS NULL OR expires=0 OR expires>?) "
            f"ORDER BY pinned DESC, (scope=?) DESC, updated DESC LIMIT ?",
            (*scopes, time.time(), scope, limit)).fetchall()
        return [Fact(r["id"], r["text"], r["tags"], r["scope"], r["created"], r["updated"], r["expires"], r["last_used"]) for r in rows]

    def facts_table(self, scope: str) -> list[dict]:

        return [dict(r) for r in self.db.execute(
            "SELECT id, scope, text, tags, created, updated, hits, pinned, "
            "expires, last_used FROM facts WHERE scope=? "
            "ORDER BY pinned DESC, updated DESC", (scope,)).fetchall()]

    def expire_facts(self) -> int:

        cur = self.db.execute(
            "DELETE FROM facts WHERE expires>0 AND expires<=?", (time.time(),))
        self.db.commit()
        return int(cur.rowcount or 0)

    def move_facts(self, from_scope: str, to_scope: str) -> int:



        with self.db.transaction():
            rows = self.db.execute("SELECT id, text FROM facts WHERE scope=?",
                                   (from_scope,)).fetchall()
            moved = 0
            for row in rows:
                try:
                    self.db.execute("UPDATE facts SET scope=? WHERE id=?",
                                    (to_scope, row["id"]))
                    moved += 1
                except sqlite3.IntegrityError:


                    self.db.execute("DELETE FROM facts WHERE id=?", (row["id"],))
        return moved

    def facts_block(self, budget: int, scope: str = "default") -> str:

        out, used = [], 0
        for f in self.facts(scope=scope):
            line = f"#{f.id} {f.text}"
            if used + len(line) > budget:
                break
            out.append(line)
            used += len(line) + 1
        return "\n".join(out)


    def open_session(self, sid: str, source: str = "cli", title: str = "",
                     scope: str = "default") -> None:
        now = time.time()
        self.db.execute(
            "INSERT OR IGNORE INTO sessions(id,title,source,scope,created,updated) "
            "VALUES (?,?,?,?,?,?)", (sid, title, source, scope, now, now))
        self.db.commit()


    def seen_user(self, scope: str, label: str = "", name: str = "",
                  address: str = "") -> dict:
        now = time.time()
        self.db.execute(
            "INSERT INTO users(scope,label,name,address,created,last_seen,turns) "
            "VALUES (?,?,?,?,?,?,1) "
            "ON CONFLICT(scope) DO UPDATE SET last_seen=excluded.last_seen, "
            "turns=turns+1, label=CASE WHEN excluded.label != '' "
            "THEN excluded.label ELSE users.label END, "
            "name=CASE WHEN users.name = '' AND excluded.name != '' "
            "THEN excluded.name ELSE users.name END, "
            "address=CASE WHEN users.address = '' AND excluded.address != '' "
            "THEN excluded.address ELSE users.address END",
            (scope, label, name, address, now, now))
        self.db.commit()
        return self.user(scope)

    def user(self, scope: str) -> dict:
        row = self.db.execute("SELECT * FROM users WHERE scope=?", (scope,)).fetchone()
        return dict(row) if row else {}

    def users(self) -> list[dict]:
        return [dict(r) for r in self.db.execute(
            "SELECT * FROM users ORDER BY last_seen DESC").fetchall()]

    def interlocutor(self, scope: str) -> dict:

        user = self.user(scope)
        if not user:
            return {"scope": scope, "name": "", "gender": "unknown",
                    "address": "", "summary": ""}
        gender = user.get("gender") or "unknown"
        if gender not in {"male", "female", "unknown"}:
            gender = "unknown"
        return {"scope": scope, "name": user.get("name") or "",
                "gender": gender, "address": user.get("address") or "",
                "summary": user.get("summary") or ""}

    def update_interlocutor(self, scope: str, *, name: str | None = None,
                            gender: str | None = None,
                            address: str | None = None,
                            summary: str | None = None) -> dict:
        if gender is not None and gender not in {"male", "female", "unknown"}:
            raise ValueError("gender: male | female | unknown")
        now = time.time()
        self.db.execute(
            "INSERT OR IGNORE INTO users(scope,label,created,last_seen,turns) "
            "VALUES (?,'',?,?,0)", (scope, now, now))
        values = {"name": name, "gender": gender, "address": address,
                  "summary": summary}
        values = {key: value.strip() if isinstance(value, str) else value
                  for key, value in values.items() if value is not None}
        if values:
            sets = ", ".join(f"{key}=?" for key in values)
            self.db.execute(f"UPDATE users SET {sets} WHERE scope=?",
                            (*values.values(), scope))
            self.db.commit()
        return self.interlocutor(scope)

    def set_user_setting(self, scope: str, key: str, value) -> None:


        now = time.time()


        with self.db.transaction():
            self.db.execute(
                "INSERT OR IGNORE INTO users(scope,label,created,last_seen,turns) "
                "VALUES (?,'',?,?,0)", (scope, now, now))
            cur = self.user(scope).get("settings") or "{}"
            try:
                data = json.loads(cur)
                if not isinstance(data, dict):
                    raise ValueError("настройки не словарь")
            except (json.JSONDecodeError, ValueError) as error:
                _log.warning("настройки %s битые (%s), начинаю с чистого", scope, error)
                data = {}
            data[key] = value
            self.db.execute("UPDATE users SET settings=? WHERE scope=?",
                            (json.dumps(data, ensure_ascii=False), scope))

    def user_setting(self, scope: str, key: str, default=None):
        return json.loads(self.user(scope).get("settings") or "{}").get(key, default)

    def log(self, sid: str, role: str, content: str,
            tool_name: str = "", payload: dict | None = None) -> None:
        self.db.execute(
            "INSERT INTO messages(session_id,role,content,tool_name,payload,ts) "
            "VALUES (?,?,?,?,?,?)",
            (sid, role, content or "", tool_name,
             json.dumps(payload, ensure_ascii=False) if payload else "", time.time()))
        self.db.execute("UPDATE sessions SET updated=? WHERE id=?", (time.time(), sid))
        self.db.commit()

    def transcript(self, sid: str, *, scope: str | None = None) -> list[dict]:
        if scope is not None:
            rows = self.db.execute(
                "SELECT m.id, m.role, m.content, m.tool_name FROM messages m "
                "JOIN sessions s ON s.id=m.session_id "
                f"WHERE m.session_id=? AND {MESSAGE_SCOPE_SQL}=? ORDER BY m.id",
                (sid, scope)).fetchall()
            return [dict(r) for r in rows]
        rows = self.db.execute(
            "SELECT id, role, content, tool_name FROM messages "
            "WHERE session_id=? ORDER BY id",
            (sid,)).fetchall()
        return [dict(r) for r in rows]

    def search(self, query: str, limit: int = 8, scope: str | None = None) -> list[dict]:

        scope = current_scope() if scope is None else scope
        try:
            rows = self.db.execute(
                "SELECT m.session_id, m.role, snippet(messages_fts,0,'«','»','…',18) AS snip, m.ts "
                "FROM messages_fts f JOIN messages m ON m.id=f.rowid "
                "JOIN sessions s ON s.id=m.session_id "
                f"WHERE messages_fts MATCH ? AND {MESSAGE_SCOPE_SQL}=? "
                "AND m.role IN ('user','assistant') "
                "AND instr(m.session_id, ?) = 0 ORDER BY rank LIMIT ?",
                (fts_query(query), scope, GAME_MARK, limit)).fetchall()
        except sqlite3.OperationalError as error:


            if "malformed" in str(error).lower() or "corrupt" in str(error).lower():
                _log.error("индекс поиска повреждён: %s", error)
            else:
                _log.debug("поисковый запрос не разобран: %s", error)
            return []
        return [dict(r) for r in rows]

    def admin_search_all_scopes(self, query: str, limit: int = 20) -> list[dict]:

        try:
            rows = self.db.execute(
                f"SELECT m.session_id, {MESSAGE_SCOPE_SQL} AS scope, m.role, "
                "snippet(messages_fts,0,'«','»','…',18) AS snip, m.ts "
                "FROM messages_fts f JOIN messages m ON m.id=f.rowid "
                "JOIN sessions s ON s.id=m.session_id "
                "WHERE messages_fts MATCH ? ORDER BY rank LIMIT ?",
                (fts_query(query), limit)).fetchall()
        except sqlite3.OperationalError as error:


            if "malformed" in str(error).lower() or "corrupt" in str(error).lower():
                _log.error("индекс поиска повреждён: %s", error)
            else:
                _log.debug("поисковый запрос не разобран: %s", error)
            return []
        return [dict(row) for row in rows]

    def recent_sessions(self, limit: int = 10, *, scope: str | None = None) -> list[dict]:
        if scope is not None:
            rows = self.db.execute(
                "SELECT id, title, source, updated FROM sessions WHERE scope=? "
                "ORDER BY updated DESC LIMIT ?", (scope,limit)).fetchall()
            return [dict(row) for row in rows]
        rows = self.db.execute(
            "SELECT id, title, source, updated FROM sessions ORDER BY updated DESC LIMIT ?",
            (limit,)).fetchall()
        return [dict(r) for r in rows]


    def kb_add(self, title: str, summary: str, sources: str = "",
               tags: str = "", status: str = "draft", score: float = 0) -> int:
        now = time.time()
        cur = self.db.execute(
            "INSERT INTO kb_docs(title,summary,sources,tags,status,score,created,updated) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (title, summary, sources, tags, status, score, now, now))
        self.db.commit()
        return int(cur.lastrowid)

    def kb_search(self, query: str, limit: int = 5,
                  approved_only: bool = False) -> list[dict]:
        try:
            rows = self.db.execute(
                "SELECT d.id, d.title, d.summary, d.sources, d.tags, d.status, d.score "
                "FROM kb_fts f JOIN kb_docs d ON d.id = f.rowid "
                "WHERE kb_fts MATCH ? " +
                ("AND d.status='approved' " if approved_only else "") +
                "ORDER BY rank LIMIT ?", (fts_query(query), limit)).fetchall()
        except sqlite3.OperationalError:

            like = f"%{query}%"
            rows = self.db.execute(
                "SELECT id,title,summary,sources,tags,status,score FROM kb_docs "
                "WHERE (title LIKE ? OR summary LIKE ?) " +
                ("AND status='approved' " if approved_only else "") +
                "ORDER BY created DESC, id DESC LIMIT ?", (like, like, limit)).fetchall()
            # A broken FTS index also prevents the update trigger from recording hits.
            return [dict(row) for row in rows]
        out = [dict(r) for r in rows]
        for r in out:
            self.db.execute("UPDATE kb_docs SET hits=hits+1 WHERE id=?", (r["id"],))
        self.db.commit()
        return out

    def kb_count(self) -> int:
        return int(self.db.execute("SELECT count(*) FROM kb_docs").fetchone()[0])

    def kb_list(self, status: str = "", limit: int = 50) -> list[dict]:
        sql = "SELECT id,title,tags,status,score,created,hits FROM kb_docs"
        args: tuple = ()
        if status:
            sql += " WHERE status=?"
            args = (status,)
        sql += " ORDER BY created DESC, id DESC LIMIT ?"
        return [dict(r) for r in self.db.execute(sql, (*args, limit)).fetchall()]

    def kb_update(self, doc_id: int, summary: str, sources: str = "") -> bool:
        cur = self.db.execute(
            "UPDATE kb_docs SET summary=?, sources=?, updated=? WHERE id=?",
            (summary, sources, time.time(), doc_id))
        self.db.commit()
        return bool(cur.rowcount)

    def kb_set_status(self, doc_id: int, status: str) -> bool:
        cur = self.db.execute("UPDATE kb_docs SET status=?, updated=? WHERE id=?",
                              (status, time.time(), doc_id))
        self.db.commit()
        return bool(cur.rowcount)

    def kb_delete(self, doc_id: int) -> bool:
        cur = self.db.execute("DELETE FROM kb_docs WHERE id=?", (doc_id,))
        self.db.commit()
        return bool(cur.rowcount)


    def record_swap(self, profile: str, seconds: float, ok: bool) -> None:
        self.db.execute(
            "INSERT INTO model_swaps(profile,seconds,ok,ts) VALUES (?,?,?,?)",
            (profile, seconds, int(ok), time.time()))
        self.db.commit()

    def swap_estimate(self, profile: str) -> float:
        row = self.db.execute(
            "SELECT AVG(seconds) AS s FROM model_swaps WHERE profile=? AND ok=1 "
            "AND ts > ? ", (profile, time.time() - 90 * 86400)).fetchone()
        return float(row["s"]) if row and row["s"] else 0.0


    def touch_skill(self, name: str) -> None:
        self.db.execute(
            "INSERT INTO skill_usage(name,loads,last) VALUES (?,1,?) "
            "ON CONFLICT(name) DO UPDATE SET loads=loads+1, last=excluded.last",
            (name, time.time()))
        self.db.commit()


    def add_episode(self, session_id: str, title: str, summary: str, scope: str = "default", sentiment: str = "neutral", outcome: str = "", turns: int = 0, why: str = "", mood: str = "", rule: str = "", confidence: float = 0.0) -> int:
        cur = self.db.execute(
            "INSERT INTO episodes(session_id,scope,title,summary,sentiment,outcome,turns,created,why,mood,rule,confidence) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (session_id, scope, title, summary, sentiment, outcome, turns, time.time(),
             str(why or "")[:1200], str(mood or "")[:600], str(rule or "")[:600],
             max(0.0, min(1.0, float(confidence)))))
        self.db.commit()
        return int(cur.lastrowid)

    def episodes(self, scope: str | None = None, limit: int = 20) -> list[dict]:
        scope = current_scope() if scope is None else scope
        sql = "SELECT * FROM episodes WHERE scope=?"
        args: tuple = (scope,)
        sql += " ORDER BY created DESC LIMIT ?"
        return [dict(r) for r in self.db.execute(sql, (*args, limit)).fetchall()]

    def search_episodes(self, query: str, limit: int = 5,
                        scope: str | None = None) -> list[dict]:
        scope = current_scope() if scope is None else scope
        try:
            rows = self.db.execute(
                "SELECT e.* FROM episodes_fts f JOIN episodes e ON e.id=f.rowid "
                "WHERE episodes_fts MATCH ? AND e.scope=? ORDER BY rank LIMIT ?",
                (fts_query(query), scope, limit)).fetchall()
        except sqlite3.OperationalError:
            like = f"%{query}%"
            rows = self.db.execute(
                "SELECT * FROM episodes WHERE scope=? AND (title LIKE ? OR summary LIKE ?) "
                "ORDER BY created DESC LIMIT ?", (scope, like, like, limit)).fetchall()
        return [dict(r) for r in rows]

    def add_scene(self, scope: str, topic: str, summary: str,
                  outcome: str, episode_ids: list[int],
                  period_start: float, period_end: float) -> int:
        result = self.db.execute(
            "INSERT INTO scenes(scope,topic,summary,outcome,period_start,period_end,"
            "episode_ids,created) VALUES (?,?,?,?,?,?,?,?)",
            (scope, topic, summary, outcome, period_start, period_end,
             ",".join(str(value) for value in episode_ids), time.time()))
        self.db.commit()
        return int(result.lastrowid)

    def scenes(self, scope: str, limit: int = 20) -> list[dict]:
        return [dict(row) for row in self.db.execute(
            "SELECT * FROM scenes WHERE scope=? ORDER BY period_end DESC LIMIT ?",
            (scope, limit))]

    def search_scenes(self, query: str, scope: str, limit: int = 5) -> list[dict]:
        try:
            rows = self.db.execute(
                "SELECT s.* FROM scenes_fts f JOIN scenes s ON s.id=f.rowid "
                "WHERE scenes_fts MATCH ? AND s.scope=? ORDER BY rank LIMIT ?",
                (fts_query(query), scope, limit)).fetchall()
        except sqlite3.OperationalError:
            like = f"%{query}%"
            rows = self.db.execute(
                "SELECT * FROM scenes WHERE scope=? AND (topic LIKE ? OR summary LIKE ?) "
                "ORDER BY period_end DESC LIMIT ?", (scope, like, like, limit)).fetchall()
        return [dict(row) for row in rows]

    def unscened_episodes(self, scope: str, limit: int = 20) -> list[dict]:
        used: set[int] = set()
        for row in self.db.execute("SELECT episode_ids FROM scenes WHERE scope=?",
                                   (scope,)):
            used.update(int(value) for value in (row["episode_ids"] or "").split(",")
                        if value.isdigit())
        return [episode for episode in reversed(self.episodes(scope=scope, limit=limit))
                if int(episode["id"]) not in used]

    def persona(self, scope: str) -> dict:
        row = self.db.execute("SELECT * FROM personas WHERE scope=?", (scope,)).fetchone()
        return dict(row) if row else {"scope": scope, "text": "", "manual": 0,
                                      "source_count": 0, "updated": 0}

    def persona_set(self, scope: str, text: str, *, manual: bool,
                    source_count: int | None = None) -> dict:
        previous = self.persona(scope)
        count = previous["source_count"] if source_count is None else source_count
        self.db.execute(
            "INSERT INTO personas(scope,text,manual,source_count,updated) VALUES (?,?,?,?,?) "
            "ON CONFLICT(scope) DO UPDATE SET text=excluded.text, manual=excluded.manual, "
            "source_count=excluded.source_count, updated=excluded.updated "
            "WHERE personas.manual=0 OR excluded.manual=1",
            (scope, text.strip()[:4000], int(manual), int(count), time.time()))
        self.db.commit()
        return self.persona(scope)

    def memory_source_count(self, scope: str) -> int:
        facts = self.db.execute("SELECT count(*) n FROM facts WHERE scope=?",
                                (scope,)).fetchone()["n"]
        episodes = self.db.execute("SELECT count(*) n FROM episodes WHERE scope=?",
                                   (scope,)).fetchone()["n"]
        return int(facts) + int(episodes)


    def mood(self, scope: str = "default") -> dict:

        row = self.db.execute("SELECT valence, arousal, energy, updated, note "
                              "FROM mood WHERE scope=?", (scope,)).fetchone()
        if row is None:
            return {"valence": 0.0, "arousal": 0.0, "energy": 0.0,
                    "updated": 0.0, "note": ""}
        return {"valence": float(row[0] or 0), "arousal": float(row[1] or 0),
                "energy": float(row[2] or 0), "updated": float(row[3] or 0),
                "note": str(row[4] or "")}

    def mood_set(self, scope: str, *, valence: float, arousal: float,
                 energy: float, updated: float, note: str = "") -> None:

        self.db.execute(
            "INSERT INTO mood(scope,valence,arousal,energy,updated,note) "
            "VALUES (?,?,?,?,?,?) ON CONFLICT(scope) DO UPDATE SET "
            "valence=excluded.valence, arousal=excluded.arousal, "
            "energy=excluded.energy, updated=excluded.updated, "
            "note=excluded.note",
            (scope, float(valence), float(arousal), float(energy),
             float(updated), str(note)[:200]))
        self.db.commit()


    def habits_upsert(self, scope: str, topic: str, weekday: int, *,
                      episode_ids: list[int], count: int, span_days: float,
                      confidence: float, mean_hour: float,
                      first_seen: float, updated: float) -> int:

        cur = self.db.execute(
            "INSERT INTO habit_candidates(scope,topic,weekday,episode_ids,"
            "count,span_days,confidence,mean_hour,status,confirmed_at,"
            "first_seen,updated) VALUES (?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(scope,topic,weekday) DO UPDATE SET "
            "episode_ids=excluded.episode_ids, count=excluded.count, "
            "span_days=excluded.span_days, confidence=excluded.confidence, "
            "mean_hour=excluded.mean_hour, first_seen=excluded.first_seen, "
            "updated=excluded.updated",
            (scope, str(topic), int(weekday),
             json.dumps([int(i) for i in episode_ids or []]),
             int(count), float(span_days), float(confidence),
             float(mean_hour), "candidate", 0.0,
             float(first_seen), float(updated)))
        self.db.commit()
        return int(cur.lastrowid or 0)

    def habits(self, scope: str, status: str = "") -> list[dict]:

        sql = ("SELECT * FROM habit_candidates WHERE scope=?"
               + (" AND status=?" if status else "")
               + " ORDER BY count DESC, span_days DESC, topic")
        rows = (self.db.execute(sql, (scope, status) if status else (scope,))
                .fetchall())
        return [dict(r) for r in rows]


    def episode_links_save(self, links: list[dict], *, now: float = 0.0) -> int:

        stamp = now or time.time()
        wrote = 0
        for link in links or []:
            a, b = int(link.get("a") or 0), int(link.get("b") or 0)
            if a <= 0 or b <= 0 or a == b:
                continue
            lo, hi = min(a, b), max(a, b)
            self.db.execute(
                "INSERT INTO episode_links(a,b,why,score,updated) "
                "VALUES (?,?,?,?,?) ON CONFLICT(a,b) DO UPDATE SET "
                "why=excluded.why, score=excluded.score, "
                "updated=excluded.updated",
                (lo, hi, str(link.get("why") or ""),
                 float(link.get("score") or 0.0), stamp))
            wrote += 1
        if wrote:
            self.db.commit()
        return wrote

    def episode_links_of(self, ids: list[int], scope: str = "",
                         limit: int = 6) -> list[dict]:

        wanted = [int(i) for i in ids or [] if int(i) > 0]
        if not wanted:
            return []
        marks = ",".join("?" * len(wanted))
        rows = self.db.execute(
            "SELECT l.a, l.b, l.why, l.score, e.id AS other_id, "
            "e.title AS other_title, e.created AS other_created "
            "FROM episode_links l JOIN episodes e "
            f"ON e.id = CASE WHEN l.a IN ({marks}) THEN l.b ELSE l.a END "
            f"WHERE (l.a IN ({marks}) OR l.b IN ({marks})) AND e.scope=? "
            "ORDER BY l.score DESC LIMIT ?",
            (*wanted, *wanted, *wanted, scope or "default", int(limit))
            ).fetchall()
        return [dict(r) for r in rows]

    def habit(self, habit_id: int, *, scope: str | None = None) -> dict | None:
        sql = "SELECT * FROM habit_candidates WHERE id=?"
        if scope is not None:
            sql += " AND scope=?"
        row = self.db.execute(sql, (int(habit_id),) if scope is None else (int(habit_id), scope)).fetchone()
        return dict(row) if row else None

    def habit_set_status(self, habit_id: int, status: str,
                         when: float = 0.0, *, scope: str | None = None) -> bool:
        sql = "UPDATE habit_candidates SET status=?, confirmed_at=? WHERE id=?"
        params: tuple[str | float | int, ...] = (status, float(when), int(habit_id))
        if scope is not None:
            sql += " AND scope=?"
            params += (scope,)
        cur = self.db.execute(sql, params)
        self.db.commit()
        return bool(cur.rowcount)

    def habit_drop(self, habit_id: int) -> bool:

        cur = self.db.execute(
            "DELETE FROM habit_candidates WHERE id=? AND status='candidate'",
            (int(habit_id),))
        self.db.commit()
        return bool(cur.rowcount)


    def trait_add(self, scope: str, kind: str, text: str, *,
                  origin: str = "", episode_id: int = 0,
                  source: str = "self", created: float = 0.0) -> int:

        # SQLite keeps the previous lastrowid when a trigger ignores this insert.
        with self.db.transaction("traits.add"):
            cur = self.db.execute(
                "INSERT INTO traits(scope,kind,text,origin,episode_id,source,"
                "status,created,updated) VALUES (?,?,?,?,?,?, 'active', ?, ?)",
                (scope, str(kind)[:16], str(text)[:2000], str(origin)[:600],
                 int(episode_id), str(source)[:8], float(created), float(created)))
            if cur.rowcount != 1 or not cur.lastrowid:
                raise ValueError("Не удалось записать черту. Проверь список черт и повтори попытку.")
            return int(cur.lastrowid)

    def traits(self, scope: str, status: str = "active") -> list[dict]:
        rows = self.db.execute(
            "SELECT * FROM traits WHERE scope=? AND status=? "
            "ORDER BY created DESC, id DESC", (scope, status)).fetchall()
        return [dict(r) for r in rows]

    def trait_set_status(self, trait_id: int, status: str,
                         when: float = 0.0) -> bool:

        cur = self.db.execute(
            "UPDATE traits SET status=?, retired_at=?, updated=? WHERE id=?",
            (status, float(when) if status == "retired" else 0.0,
             float(when), int(trait_id)))
        self.db.commit()
        return bool(cur.rowcount)

    def admin_search_episodes_all_scopes(self, query: str,
                                         limit: int = 20) -> list[dict]:

        try:
            rows = self.db.execute(
                "SELECT e.* FROM episodes_fts f JOIN episodes e ON e.id=f.rowid "
                "WHERE episodes_fts MATCH ? ORDER BY rank LIMIT ?",
                (fts_query(query), limit)).fetchall()
        except sqlite3.OperationalError as error:


            if "malformed" in str(error).lower() or "corrupt" in str(error).lower():
                _log.error("индекс поиска повреждён: %s", error)
            else:
                _log.debug("поисковый запрос не разобран: %s", error)
            return []
        return [dict(row) for row in rows]

    def add_candidate(self, text: str, scope: str = "default",
                      session_id: str = "", confidence: float = 0.5,
                      status: str = "pending") -> bool:
        text = " ".join(text.split())
        if not text:
            return False

        known = {f.text.lower() for f in self.facts(scope=scope)}
        if text.lower() in known:
            return False
        try:
            self.db.execute(
                "INSERT INTO fact_candidates(scope,text,source_session,confidence,"
                "status,created) VALUES (?,?,?,?,?,?)",
                (scope, text, session_id, confidence, status, time.time()))
            self.db.commit()
            return True
        except sqlite3.IntegrityError:
            return False

    def candidates(self, scope: str = "", status: str = "pending",
                   limit: int = 30) -> list[dict]:
        sql = "SELECT * FROM fact_candidates WHERE status=?"
        args: list = [status]
        if scope:
            sql += " AND scope=?"
            args.append(scope)
        sql += " ORDER BY confidence DESC, created DESC LIMIT ?"
        args.append(limit)
        return [dict(r) for r in self.db.execute(sql, tuple(args)).fetchall()]

    def resolve_candidate(self, cand_id: int, approve: bool) -> str:
        with self.db.transaction("memory.candidate"), self.db.savepoint():
            row = self.db.execute("SELECT * FROM fact_candidates WHERE id=? AND status='pending'",
                                  (cand_id,)).fetchone()
            if row is None:
                return f"нет кандидата #{cand_id}"
            self.db.execute("UPDATE fact_candidates SET status=? WHERE id=?",
                            ("approved" if approve else "rejected", cand_id))
            if approve:
                return self.add_fact(row["text"], scope=row["scope"])
            return "отклонено"

    def request_access(self, chat_id: str, label: str = "", note: str = "") -> str:

        row = self.db.execute("SELECT status FROM access_requests WHERE chat_id=?",
                              (str(chat_id),)).fetchone()
        if row:
            return row["status"]
        self.db.execute(
            "INSERT INTO access_requests(chat_id,label,note,status,created) "
            "VALUES (?,?,?,'pending',?)",
            (str(chat_id), label, note, time.time()))
        self.db.commit()
        return "new"

    def decide_access(self, chat_id: str, approve: bool) -> bool:
        cur = self.db.execute(
            "UPDATE access_requests SET status=?, decided=? WHERE chat_id=?",
            ("approved" if approve else "denied", time.time(), str(chat_id)))
        self.db.commit()
        return bool(cur.rowcount)

    def access_status(self, chat_id: str) -> str:
        row = self.db.execute("SELECT status FROM access_requests WHERE chat_id=?",
                              (str(chat_id),)).fetchone()
        return row["status"] if row else ""

    def access_list(self, status: str = "") -> list[dict]:
        sql = "SELECT * FROM access_requests"
        args: tuple = ()
        if status:
            sql += " WHERE status=?"
            args = (status,)
        sql += " ORDER BY created DESC"
        return [dict(r) for r in self.db.execute(sql, args).fetchall()]


    def briefing(self, chat_id: str) -> dict:
        row = self.db.execute("SELECT * FROM briefings WHERE chat_id=?",
                              (str(chat_id),)).fetchone()
        return dict(row) if row else {}

    def briefing_set(self, chat_id: str, **fields) -> dict:
        allowed = {"enabled", "deliver_at", "prepare_min", "city",
                   "topics", "last_sent"}
        fields = {k: v for k, v in fields.items() if k in allowed}
        self.db.execute(
            "INSERT OR IGNORE INTO briefings(chat_id, updated) VALUES (?,?)",
            (str(chat_id), time.time()))
        if fields:
            sets = ", ".join(f"{k}=?" for k in fields)
            self.db.execute(f"UPDATE briefings SET {sets}, updated=? WHERE chat_id=?",
                            (*fields.values(), time.time(), str(chat_id)))
        self.db.commit()
        return self.briefing(chat_id)

    def briefings(self, enabled_only: bool = True) -> list[dict]:
        sql = "SELECT * FROM briefings"
        if enabled_only:
            sql += " WHERE enabled=1"
        return [dict(r) for r in self.db.execute(sql)]

    def briefing_enqueue(self, chat_id: str, text: str, deliver_ts: float) -> int:
        cur = self.db.execute(
            "INSERT INTO briefing_queue(chat_id,text,deliver_ts,created) "
            "VALUES (?,?,?,?)", (str(chat_id), text, deliver_ts, time.time()))
        self.db.commit()
        return int(cur.lastrowid)

    def briefing_due(self, now: float) -> list[dict]:
        return [dict(r) for r in self.db.execute(
            "SELECT * FROM briefing_queue WHERE sent=0 AND deliver_ts<=? "
            "ORDER BY deliver_ts", (now,))]

    def briefing_pending(self, chat_id: str) -> bool:
        row = self.db.execute(
            "SELECT 1 FROM briefing_queue WHERE chat_id=? AND sent=0 LIMIT 1",
            (str(chat_id),)).fetchone()
        return row is not None

    def briefing_mark_sent(self, queue_id: int) -> None:
        self.db.execute("UPDATE briefing_queue SET sent=1 WHERE id=?", (queue_id,))
        self.db.commit()


    def daily_add(self, scope: str, kind: str, text: str,
                  due: float = 0.0) -> int:
        text = " ".join(text.split())
        if not text:
            raise ValueError("пустой текст")


        same = self.db.execute(
            "SELECT id FROM daily_items WHERE scope=? AND kind=? AND text=? "
            "AND status='pending' AND (kind NOT IN ('reminder','question') OR due=?) "
            "LIMIT 1", (scope, kind, text, float(due))).fetchone()
        if same:
            return int(same["id"])
        result = self.db.execute(
            "INSERT INTO daily_items(scope,kind,text,due,status,created) "
            "VALUES (?,?,?,?, 'pending', ?)",
            (scope, kind, text, float(due), time.time()))
        self.db.commit()
        return int(result.lastrowid)

    def daily_items(self, scope: str, *, kind: str = "",
                    status: str = "pending", since: float | None = None,
                    until: float | None = None, limit: int = 100) -> list[dict]:


        where: list[str] = ["scope=?"]
        args: list[Any] = [scope]
        if kind:
            where.append("kind=?"); args.append(kind)
        if status:
            where.append("status=?"); args.append(status)
        if since is not None:
            where.append("due>=?"); args.append(float(since))
        if until is not None:
            where.append("due<?"); args.append(float(until))
        args.append(max(1, int(limit)))
        return [dict(row) for row in self.db.execute(
            f"SELECT * FROM daily_items WHERE {' AND '.join(where)} "
            "ORDER BY CASE WHEN due=0 THEN created ELSE due END, id LIMIT ?",
            tuple(args))]

    def daily_due(self, now: float, *, scope: str | None = None) -> list[dict]:
        return [dict(row) for row in self.db.execute(
            "SELECT * FROM daily_items WHERE status='pending' AND due>0 "
            "AND due<=? AND kind IN ('reminder','question','promise') "
            "AND (? IS NULL OR scope=?) ORDER BY due, id", (float(now), scope, scope))]

    def daily_mark(self, item_id: int, status: str) -> None:
        self.db.execute(
            "UPDATE daily_items SET status=?, notified=? WHERE id=?",
            (status, time.time() if status in {"sent", "reminded"} else 0,
             int(item_id)))
        self.db.commit()

    def daily_cancel_latest(self, scope: str, kinds: tuple[str, ...]) -> dict | None:
        marks = ",".join("?" for _ in kinds)
        row = self.db.execute(
            f"SELECT * FROM daily_items WHERE scope=? AND status='pending' "
            f"AND kind IN ({marks}) ORDER BY id DESC LIMIT 1",
            (scope, *kinds)).fetchone()
        if row is None:
            return None
        self.daily_mark(int(row["id"]), "dismissed")
        return dict(row)

    def daily_delivered(self, scope: str, kind: str, day: str) -> bool:
        return self.db.execute(
            "SELECT 1 FROM daily_deliveries WHERE scope=? AND kind=? AND day=?",
            (scope, kind, day)).fetchone() is not None

    def daily_mark_delivered(self, scope: str, kind: str, day: str) -> None:
        self.db.execute(
            "INSERT OR IGNORE INTO daily_deliveries(scope,kind,day,sent) "
            "VALUES (?,?,?,?)", (scope, kind, day, time.time()))
        self.db.commit()

    def skill_stats(self) -> list[dict]:
        return [dict(r) for r in self.db.execute(
            "SELECT name, loads, last FROM skill_usage ORDER BY loads DESC").fetchall()]
