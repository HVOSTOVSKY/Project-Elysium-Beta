"""Recover interrupted transcript trims only for their original content and session."""

import hashlib
import sqlite3
from contextlib import closing
from types import SimpleNamespace

import pytest

from ely.core.loop import Agent
from ely.kernel.journal import Journal


def sample(root, db):
    agent = Agent.__new__(Agent)
    agent.cfg = SimpleNamespace(agent=SimpleNamespace(resume_last=80))
    agent.store = SimpleNamespace(db=db)
    agent.session_id = agent.history_id = "tg-1-игра-7"
    agent.journal = log = Journal(root, agent.history_id)
    agent.messages = []
    log.write("message", t=1, message={"role": "assistant", "content": "kept"})
    kept = log.path.read_bytes()
    log.write("message", t=3, message={"role": "assistant", "content": "removed"})
    db.execute("CREATE TABLE journal_edits(session TEXT PRIMARY KEY, cutoff REAL, src TEXT, dst TEXT)")
    db.execute("INSERT INTO journal_edits VALUES(?,?,?,?)",
               (agent.history_id, 2, hashlib.sha256(log.path.read_bytes()).hexdigest(),
                hashlib.sha256(kept).hexdigest()))
    db.commit()
    return agent


def test_journal_recovery_handles_restart(tmp_path):
    with closing(sqlite3.connect(":memory:")) as db:
        agent = sample(tmp_path, db)
        assert agent.resume_from_journal() == 1
        assert agent.messages[0]["content"] == "kept"
        assert not db.execute("SELECT * FROM journal_edits").fetchall()
        assert not db.in_transaction


@pytest.mark.parametrize("damage", ["cutoff=4", "dst='bad'", "src=NULL"])
def test_journal_edit_rejects_damaged_marker(tmp_path, damage):
    with closing(sqlite3.connect(":memory:")) as db:
        agent = sample(tmp_path, db)
        db.execute(f"UPDATE journal_edits SET {damage}")
        db.commit()
        raw = agent.journal.path.read_bytes()
        with pytest.raises(ValueError):
            agent.resume_from_journal()
        assert not agent.messages
        assert agent.journal.path.read_bytes() == raw
        assert db.execute("SELECT * FROM journal_edits").fetchone()
