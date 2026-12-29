"""Regression checks for campaign and memory writes on a shared connection."""

import sqlite3
import threading
from contextlib import closing

import pytest

from ely.core.store import Store


@pytest.mark.parametrize("hold", [False, True])
def test_outer_rollback_includes_first_savepoint(tmp_path, hold):
    path = tmp_path / "profile.db"
    with closing(Store(path).db) as db, closing(sqlite3.connect(path)) as reader:
        db.execute("CREATE TABLE events(name TEXT)")
        db.commit()

        def first_change():
            with db.savepoint():
                db.execute("INSERT INTO events VALUES ('pending')")
            return reader.execute("SELECT count(*) FROM events").fetchone()[0]

        if hold:
            finish = db.open_hold("test")
            visible = first_change()
            finish(False)
        else:
            with pytest.raises(ValueError, match="cancel"), db.transaction():
                visible = first_change()
                raise ValueError("cancel")
        assert visible == 0
        assert db.execute("SELECT count(*) FROM events").fetchone()[0] == 0


@pytest.mark.parametrize("hold", [False, True])
def test_failed_begin_releases_lock(tmp_path, hold):
    with closing(Store(tmp_path / "profile.db").db) as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("CREATE TABLE parent(id INTEGER PRIMARY KEY)")
        db.execute(
            "CREATE TABLE child(pid INTEGER REFERENCES parent(id) DEFERRABLE INITIALLY DEFERRED)"
        )
        db.execute("INSERT INTO child VALUES(1)")
        with pytest.raises(sqlite3.IntegrityError):
            if hold:
                db.open_hold("test")
            else:
                with db.transaction():
                    pytest.fail("failed commit allowed a new transaction")
        results = []

        def read_after_error():
            if db._lock.acquire(timeout=1):
                try:
                    results.append(
                        db.execute("SELECT count(*) FROM child").fetchone()[0]
                    )
                finally:
                    db._lock.release()

        worker = threading.Thread(target=read_after_error)
        worker.start()
        worker.join(4)
        assert results == [0]


def test_store_sees_another_process_commit(tmp_path):
    path = tmp_path / "profile.db"
    with closing(Store(path).db) as db, closing(sqlite3.connect(path)) as writer:
        before = db.version()
        writer.execute("INSERT INTO users(scope) VALUES ('another')")
        assert db.version() == before
        writer.commit()
        assert db.version() != before
        assert not db.in_transaction


def test_slow_hold_reports_commit_time_without_query(tmp_path, caplog, monkeypatch):
    import time

    with closing(Store(tmp_path / "profile.db").db) as db:
        db._slow_lock = 0.001
        original = db._with_retry

        def delayed(fn):
            if getattr(fn, "__name__", "") == "commit":
                time.sleep(0.01)
            return original(fn)

        monkeypatch.setattr(db, "_with_retry", delayed)
        with db.transaction("game"):
            db.execute("INSERT INTO users(scope) VALUES ('private-chat')")
        assert "commit" in caplog.text and "game" in caplog.text
        assert "private-chat" not in caplog.text


def test_busy_limit_nested_timeout_and_cleanup(tmp_path):
    with closing(Store(tmp_path / "profile.db").db) as db:
        def read():
            return db.execute("PRAGMA busy_timeout").fetchone()[0]

        db.execute("PRAGMA busy_timeout=811")
        with pytest.raises(sqlite3.OperationalError, match="no such table"):
            with db.busy_limit(400), db.transaction("test"):
                assert read() == 400
                with db.busy_limit(600):
                    assert read() == 400
                with db.busy_limit(0):
                    assert read() == 0
                assert read() == 400
                db.execute("INSERT INTO users(scope) VALUES ('pending')")
                db.execute("SELECT * FROM unknown_table")
        assert read() == 811 and not db.in_transaction
        assert not db.execute("SELECT * FROM users WHERE scope='pending'").fetchall()
        for invalid in (-1, 1.5, True, "1"):
            with pytest.raises(ValueError), db.busy_limit(invalid):
                pytest.fail("invalid wait limit accepted")
        assert read() == 811


def test_other_threads_keep_the_original_timeout(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    with closing(Store(tmp_path / "profile.db").db) as db, ThreadPoolExecutor(1) as pool:
        started = threading.Event()

        def read():
            started.set()
            return db.execute("PRAGMA busy_timeout").fetchone()[0]

        with db.busy_limit(20):
            attempt = pool.submit(read)
            assert started.wait(2) and not attempt.done()
        assert attempt.result(timeout=3) == 5000
