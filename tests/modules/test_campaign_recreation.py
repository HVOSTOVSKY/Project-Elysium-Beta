"""Reusing a campaign name must start a separate lifetime."""

import json

from test_campaign_employment import opened


def test_first_move_after_recreation_can_only_restore_the_new_world(tmp_path):
    with opened(tmp_path) as gm:
        created = json.loads(gm.gm_create("port", "Old harbour", "Find a key", "Iris"))
        assert "error" not in created, created
        turn = json.loads(gm.gm_act("port", "wait 25m", 0))
        assert turn.get("revision") == 1, turn.get("error")
        assert gm.can_undo("port", 1)
        with gm.db.transaction("test.delete"):
            gm.db.execute("DELETE FROM gm_campaign WHERE scope='default' AND campaign='port'")
    with opened(tmp_path) as gm:
        created = json.loads(gm.gm_create("port", "Winter pier", "Sail at dawn", "Kai"))
        assert "error" not in created, created
        turn = json.loads(gm.gm_act("port", "look", 0))
        assert turn.get("revision") == 1, turn.get("error")
        gm.rewind("port", 1)
        fresh = gm._read("port")
        assert fresh["world"] == "Winter pier" and fresh["name"] == "Kai"
        assert not fresh["history"]


def _attach(gm, scope, key):
    db = gm.db
    db.execute("INSERT INTO gm_dialogue VALUES(?,?,1,'Question','Answer')", (scope, key))
    db.execute("INSERT INTO gm_album VALUES(?,?,'{}',NULL)", (scope, key))
    db.execute("INSERT INTO gm_player_focus VALUES(?,?,1,'chat','72','Iris')", (scope, key))
    owner = scope + "/member/72" if scope.startswith("forum:") else scope
    db.execute("INSERT INTO gm_sheet_drafts VALUES(?,?,1,'t','Iris','{}')", (owner, key))
    for actor in (owner, owner + "/actor/Iris"):
        db.execute("INSERT INTO gm_table_requests VALUES(?,?,1,1,'t','move','{}')", (actor, key))


def _rows(db):
    return {
        table: [tuple(r) for r in db.execute(f"SELECT scope,campaign FROM {table} ORDER BY 1,2")]
        for table in (
            "gm_player_focus", "gm_sheet_drafts", "gm_table_requests", "gm_dialogue",
            "gm_album", "gm_snapshots", "gm_activity",
        )
    }


def test_deleting_one_campaign_is_atomic_and_scoped(tmp_path):
    from contextlib import contextmanager

    import pytest

    from ely.core.scope import reset_scope, set_scope

    @contextmanager
    def player(scope):
        token = set_scope(scope)
        try:
            yield
        finally:
            reset_scope(token)

    with opened(tmp_path) as gm:
        db = gm.db
        owner = "forum:10:2"
        for scope, key in (("forum:10:20", "port"), (owner, "port-2"), ("default", "port")):
            with player(scope):
                gm.gm_create(key, "Bay", "Find a key", "Kai")
                assert json.loads(gm.gm_act(key, "look", 0))["revision"] == 1
                _attach(gm, scope, key)
        neighbours = _rows(db)
        with player(owner):
            gm.gm_create("port", "Harbour", "Get a map", "Iris")
            assert json.loads(gm.gm_act("port", "look", 0))["revision"] == 1
            _attach(gm, owner, "port")
            original = _rows(db)
            assert all(len(original[t]) > len(neighbours[t]) for t in original)
            assert json.loads(gm.gm_create("port", "Winter", "Try again", "Jo"))["error"] == "exists"
            assert _rows(db) == original
            delete = "DELETE FROM gm_campaign WHERE scope=? AND campaign='port'"
            with pytest.raises(RuntimeError, match="cancel"):
                with db.transaction("test.cancel"):
                    db.execute(delete, (owner,))
                    assert _rows(db) == neighbours
                    raise RuntimeError("cancel")
            assert _rows(db) == original
            assert gm._read("port")["world"] == "Harbour"
            with db.transaction("test.delete"):
                db.execute(delete, (owner,))
            assert _rows(db) == neighbours


def test_reuse_after_upgrade_discards_only_orphans_for_that_name(tmp_path):
    with opened(tmp_path) as gm:
        _attach(gm, "default", "other")
        others = _rows(gm.db)
        _attach(gm, "default", "port")
        gm.db.execute("INSERT INTO gm_activity VALUES('default','port',1,123)")
        gm.db.execute("INSERT INTO gm_snapshots VALUES('default','port',1,'{}')")
        gm.db.commit()
    with opened(tmp_path) as gm:
        # The orphan must still be present to exercise cleanup on creation.
        assert _rows(gm.db)["gm_snapshots"] == [("default", "port")]
        assert not gm.can_undo("port", 1)
        assert "error" not in json.loads(gm.gm_create("port", "Bay", "Find a key", "Kai"))
        assert _rows(gm.db) == others
        assert json.loads(gm.gm_act("port", "look", 0))["revision"] == 1
