"""Check launcher concurrency, old profiles and isolated model release."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier

from gamesmith import sessions


def test_history_is_read_only_after_initialization(monkeypatch):
    sessions.add_note({"name": "Example", "root": "/game"}, "checkpoint")
    commands = []
    connect = sqlite3.connect

    def watch(*args, **kwargs):
        db = connect(*args, **kwargs)
        db.set_trace_callback(commands.append)
        return db

    monkeypatch.setattr(sqlite3, "connect", watch)
    with closing(sessions._database()) as writer:
        writer.execute("BEGIN IMMEDIATE")
        assert not sessions.history(active=True)
        assert sessions.notes()[0]["text"] == "checkpoint"
    assert not any(sql.startswith(("CREATE", "ALTER")) for sql in commands)


def test_migrate_concurrent_readers(tmp_path):
    path = tmp_path / "old.sqlite3"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE sessions (id INTEGER PRIMARY KEY, root TEXT, state TEXT)")
        db.execute("INSERT INTO sessions VALUES (1, '/old', 'ended')")
    start = Barrier(6)

    def read(_):
        with closing(sqlite3.connect(path)) as db:
            start.wait(timeout=10)
            sessions._init_schema(db)
            return db.execute("SELECT root, monitor FROM sessions").fetchall()

    with ThreadPoolExecutor(6) as pool:
        assert list(pool.map(read, range(6))) == [[("/old", None)]] * 6


def test_no_implicit_daemon(monkeypatch):
    def unexpected(*args, **kwargs):
        raise AssertionError("An unconfigured launcher must not contact any daemon")

    monkeypatch.setattr(sessions.urllib.request, "build_opener", unexpected)
    assert sessions._release_model() == ""
