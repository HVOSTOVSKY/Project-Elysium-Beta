"""A failed write must not acknowledge a move, including inside a caller's transaction."""

import sqlite3
from contextlib import nullcontext

import pytest
from test_campaign_employment import opened
from test_campaign_receipts import TOKEN, begin
from test_work_commute import web


@pytest.mark.parametrize("outer", ["standalone", "transaction", "savepoint"])
@pytest.mark.parametrize("step", ["gm_move_receipts", "gm_snapshots"])
def test_failed_move_can_be_retried_once_after_restart(tmp_path, outer, step):
    with opened(tmp_path) as gm:
        move = begin(gm)
        original = gm._read_snapshot("port")[0]
        with gm.db.transaction():
            gm.db.execute("CREATE TABLE caller(event TEXT)")
            gm.db.execute(
                f"""CREATE TEMP TRIGGER fail BEFORE INSERT ON {step}
                    BEGIN SELECT RAISE(ABORT, 'storage interrupted'); END"""
            )
        context = nullcontext() if outer == "standalone" else getattr(gm.db, outer)()
        with context:
            if outer != "standalone":
                gm.db.execute("INSERT INTO caller VALUES('before')")
            with pytest.raises(sqlite3.IntegrityError, match="storage interrupted"):
                web(gm).game_say(move)
            if outer != "standalone":
                gm.db.execute("INSERT INTO caller VALUES('after')")

    with opened(tmp_path) as gm:
        assert gm._read_snapshot("port")[0] == original
        assert gm.move_revision("port", TOKEN) is None
        assert not gm.snapshots("port", 0)
        assert gm.db.execute("SELECT count(*) FROM gm_activity").fetchone()[0] == 0
        events = [r[0] for r in gm.db.execute("SELECT event FROM caller ORDER BY rowid")]
        assert events == ([] if outer == "standalone" else ["before", "after"])
        assert web(gm).game_say(move)["revision"] == 1

    with opened(tmp_path) as gm:
        assert gm.move_revision("port", TOKEN) == 1
        assert len(gm.snapshots("port", 1)) == 1
        assert len(gm._read("port")["history"]) == 1
        with pytest.raises(ValueError, match="stale"):
            web(gm).game_say(move)
        assert gm._read("port")["turn"] == 1
