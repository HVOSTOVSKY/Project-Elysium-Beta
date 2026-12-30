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


def test_slow_log_handler_does_not_block_the_next_reader(connections, monkeypatch):
    db, _, _ = connections
    db._slow_lock = 0
    logging_started = threading.Event()
    finish_log = threading.Event()

    def log(fmt, *args):
        if "замок базы держали" in fmt:
            logging_started.set()
            assert finish_log.wait(5)

    def write():
        with db.transaction("save"):
            db.execute("UPDATE log SET n=1")

    monkeypatch.setattr(sqlite_store._log, "warning", log)
    with ThreadPoolExecutor(2) as pool:
        writer = pool.submit(write)
        try:
            assert logging_started.wait(3)
            assert pool.submit(db.execute, "SELECT n FROM log").result(1).fetchone() == (1,)
        finally:
            finish_log.set()
        writer.result(3)


def test_diagnostic_failure_cannot_turn_a_successful_commit_into_a_retry(
    connections, monkeypatch
):
    db, _, reader = connections
    db._slow_lock = 0

    def full_disk(fmt, *args):
        if "замок базы держали" in fmt:
            raise OSError("diagnostic output unavailable")

    monkeypatch.setattr(sqlite_store._log, "warning", full_disk)
    with db.transaction("save"):
        db.execute("UPDATE log SET n=n+1")
    assert reader.execute("SELECT n FROM log").fetchone() == (1,)
    assert not db.in_transaction


def test_slow_reader_identifies_operation_without_query_or_parameters(
    connections, monkeypatch, caplog
):
    db, raw, _ = connections
    db._slow_lock = 0
    reading = threading.Event()
    waiting = threading.Event()
    lock = db._lock

    class ObservedLock:
        def acquire(self, blocking=True):
            if blocking and reading.is_set():
                waiting.set()
            return lock.acquire(blocking)

        def release(self):
            lock.release()

    def read(value):
        reading.set()
        return value if waiting.wait(3) else None

    raw.create_function("private_name", 1, read)
    monkeypatch.setattr(db, "_lock", ObservedLock())
    with ThreadPoolExecutor(1) as pool:
        result = pool.submit(db.execute, " select private_name(?)", ("private_value",))
        assert reading.wait(3)
        assert db.execute("SELECT 1").fetchone() == (1,)
        assert result.result(2).fetchone() == ("private_value",)
    assert "ждал замок базы" in caplog.text
    assert "SELECT" in caplog.text
    assert "private" not in caplog.text


def test_rollback_with_terminator_invalidates_snapshots(connections):
    db, _, _ = connections
    db.execute("BEGIN")
    db.execute("INSERT INTO log VALUES (2)")
    before = db.version()
    db.execute("ROLLBACK;")
    assert db.version()[1] == before[1] + 1
    assert db.execute("SELECT n FROM log").fetchall() == [(0,)]
