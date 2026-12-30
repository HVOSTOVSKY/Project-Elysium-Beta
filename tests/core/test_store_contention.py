"""Contention must not replay committed commands or multiply the native wait."""

import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from unittest.mock import Mock

import pytest

from ely.core import sqlite_store
from ely.core.sqlite_store import SQLiteConnection


@pytest.fixture
def connections(tmp_path):
    path = tmp_path / "workspace.db"
    with (
        closing(sqlite3.connect(path, check_same_thread=False)) as raw,
        closing(sqlite3.connect(path)) as writer,
    ):
        db = SQLiteConnection(raw, slow_lock=3)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE log (n INTEGER)")
        db.execute("INSERT INTO log VALUES (0)")
        db.commit()
        yield db, raw, writer


def test_blocked_second_statement_never_replays_a_committed_first_statement(
    tmp_path, connections
):
    db, _, _ = connections
    extra = tmp_path / "metadata.db"
    db.execute("ATTACH ? AS metadata", (str(extra),))
    db.execute("CREATE TABLE metadata.entries (n INTEGER)")
    with closing(sqlite3.connect(extra)) as blocker, db.busy_limit(0):
        blocker.execute("BEGIN IMMEDIATE")
        with pytest.raises(sqlite3.OperationalError) as error:
            db.executescript(
                "INSERT INTO log VALUES (1); INSERT INTO metadata.entries VALUES (2);"
            )
        assert error.value.sqlite_errorcode == sqlite3.SQLITE_BUSY
        assert db.execute("SELECT n FROM log").fetchall() == [(0,), (1,)]
        assert not db.in_transaction
        blocker.rollback()
        assert db.execute("SELECT n FROM metadata.entries").fetchall() == []


@pytest.mark.parametrize("timeout", [0, 35, 400])
def test_no_extra_timeout_after_native_busy_handler(connections, timeout):
    db, raw, writer = connections
    trace = []
    raw.set_trace_callback(trace.append)
    writer.execute("BEGIN IMMEDIATE")
    with pytest.raises(sqlite3.OperationalError) as error:
        with db.busy_limit(timeout), db.transaction("test"):
            db.execute("UPDATE log SET n=n+1")
    assert error.value.sqlite_errorcode == sqlite3.SQLITE_BUSY
    assert trace.count("UPDATE log SET n=n+1") == 1
    assert not db.in_transaction
    assert db.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
    writer.rollback()
    with db.transaction("test"):
        db.execute("UPDATE log SET n=n+1")
    assert writer.execute("SELECT n FROM log").fetchone() == (1,)


@pytest.mark.parametrize("reason", ["busy_jobs", "blocked", "snapshot"])
def test_terminal_error_does_not_sleep_holding_the_shared_lock(
    connections, reason, monkeypatch
):
    db, _, writer = connections
    sleep = Mock()
    monkeypatch.setattr(
        sqlite_store, "time", Mock(wraps=sqlite_store.time, sleep=sleep)
    )
    if reason == "snapshot":
        db.execute("BEGIN")
        assert db.execute("SELECT n FROM log").fetchone() == (0,)
        writer.execute("UPDATE log SET n=1")
        writer.commit()
        query, expected = "UPDATE log SET n=2", sqlite3.SQLITE_BUSY_SNAPSHOT
    else:
        query, expected = f"SELECT * FROM {reason}", sqlite3.SQLITE_ERROR
    with pytest.raises(sqlite3.OperationalError) as error:
        db.execute(query)
    assert error.value.sqlite_errorcode == expected
    sleep.assert_not_called()


def test_release_during_native_wait_commits_exactly_once(connections):
    db, raw, writer = connections
    seen = threading.Event()
    raw.set_trace_callback(
        lambda stmt: seen.set() if stmt.startswith("UPDATE log") else None
    )
    writer.execute("BEGIN IMMEDIATE")

    def save():
        with db.transaction("write"):
            db.execute("UPDATE log SET n=n+1")

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(save)
        try:
            assert seen.wait(5)
        finally:
            writer.rollback()
        future.result(timeout=8)
    assert writer.execute("SELECT n FROM log").fetchone() == (1,)


@pytest.mark.parametrize("succeeds", [False, True])
def test_early_retry_spends_only_unused_wait_and_restores_timeout(
    connections, monkeypatch, succeeds
):
    db, raw, _ = connections
    now = [4.0]
    limits = []

    def sleep(seconds):
        now[0] += seconds

    monkeypatch.setattr(
        sqlite_store, "time", Mock(monotonic=lambda: now[0], sleep=sleep)
    )
    raw.execute("PRAGMA busy_timeout=1000")

    def operation():
        limits.append(raw.execute("PRAGMA busy_timeout").fetchone()[0])
        if len(limits) == 2 and succeeds:
            return "saved"
        now[0] += 0.1
        failure = sqlite3.OperationalError("temporarily unavailable")
        failure.sqlite_errorcode = sqlite3.SQLITE_BUSY
        raise failure

    if succeeds:
        assert db._with_retry(operation) == "saved"
    else:
        with pytest.raises(sqlite3.OperationalError, match="temporarily unavailable"):
            db._with_retry(operation)
    assert len(limits) == (2 if succeeds else 3)
    assert 699 <= limits[1] <= 701
    if not succeeds:
        assert 99 <= limits[-1] <= 101
    assert db.execute("PRAGMA busy_timeout").fetchone()[0] == 1000
