"""A caller that handles a failed operation can still commit its own work."""

import sqlite3
from contextlib import closing

import pytest

from ely.core.sqlite_store import SQLiteConnection


@pytest.fixture
def connections(tmp_path):
    path = tmp_path / "nested.db"
    with closing(sqlite3.connect(path)) as raw, closing(sqlite3.connect(path)) as reader:
        db = SQLiteConnection(raw, slow_lock=3)
        db.execute("CREATE TABLE events(name TEXT UNIQUE)")
        yield db, reader


@pytest.mark.parametrize("outer", ["transaction", "savepoint", "hold"])
@pytest.mark.parametrize("first", [True, False])
def test_failed_child_cannot_be_committed_by_caller(connections, outer, first):
    db, reader = connections

    def operation():
        if not first:
            db.execute("INSERT INTO events VALUES ('before')")
        with pytest.raises(sqlite3.IntegrityError), db.transaction("child"):
            db.execute("INSERT INTO events VALUES ('partial')")
            db.execute("INSERT INTO events VALUES ('partial')")
        db.execute("INSERT INTO events VALUES ('after')")
        assert reader.execute("SELECT name FROM events").fetchall() == []

    if outer == "hold":
        finish = db.open_hold("parent")
        try:
            operation()
        finally:
            finish()
    else:
        with getattr(db, outer)():
            operation()

    expected = [("after",)] if first else [("before",), ("after",)]
    assert reader.execute("SELECT name FROM events ORDER BY rowid").fetchall() == expected
    assert not db.in_transaction


def test_failed_parent_discards_successful_grandchild(connections):
    db, reader = connections
    with db.transaction("outer"):
        db.execute("INSERT INTO events VALUES ('parent')")
        with pytest.raises(KeyboardInterrupt), db.transaction("child"):
            with db.transaction("grandchild"):
                db.execute("INSERT INTO events VALUES ('discarded')")
            raise KeyboardInterrupt
        with db.transaction("sibling"):
            db.execute("INSERT INTO events VALUES ('kept')")
            assert reader.execute("SELECT name FROM events").fetchall() == []
        assert [row[0] for row in db.execute("SELECT name FROM events")] == ["parent", "kept"]
    assert reader.execute("SELECT name FROM events").fetchall() == [("parent",), ("kept",)]


def test_first_successful_child_stays_in_outer_transaction(connections):
    db, reader = connections
    with pytest.raises(ValueError), db.transaction("parent"):
        with db.transaction("first change"):
            db.execute("INSERT INTO events VALUES ('later')")
        assert reader.execute("SELECT count(*) FROM events").fetchone() == (0,)
        raise ValueError
    assert reader.execute("SELECT name FROM events").fetchall() == []


@pytest.mark.parametrize("inner", ["savepoint", "transaction"])
def test_sqlite_rollback_does_not_mask_constraint_error(connections, inner):
    db, reader = connections
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"), db.transaction():
        db.execute("INSERT INTO events VALUES ('parent')")
        with getattr(db, inner)():
            db.execute("INSERT OR ROLLBACK INTO events VALUES ('parent')")
    assert reader.execute("SELECT name FROM events").fetchall() == []
    assert not db.in_transaction
    with db.transaction():
        db.execute("INSERT INTO events VALUES ('retry')")
    assert reader.execute("SELECT name FROM events").fetchall() == [("retry",)]
