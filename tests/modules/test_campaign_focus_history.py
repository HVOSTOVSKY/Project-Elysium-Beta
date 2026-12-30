"""Each participant's seat follows one character through renames and undo."""

import json
import sqlite3

import pytest
from test_campaign_resume import open_party

from ely.core.scope import reset_scope, set_scope


def party(gm, key="bay"):
    gm.gm_create(key, "Quay", "Pilot", "Iris")
    assert json.loads(gm.gm_hero(key, "Sailor", "Ari"))["revision"] == 1
    gm.focus_hero(key, "hall", "one", "Ari", 1)
    gm.focus_hero(key, "hall", "two", "Iris", 1)
    gm.focus_hero(key, "deck", "two", "Ari", 1)


def focus(gm, key="bay"):
    state = gm._read(key)
    return [
        gm.player_focus(key, ch, who, state)
        for ch, who in (("hall", "one"), ("hall", "two"), ("deck", "two"))
    ]


@pytest.mark.parametrize("way", ["sheet", "edit", "lead"])
def test_character_selection_follows_rename_across_channels_and_restart(tmp_path, way):
    with open_party(tmp_path) as (gm, _):
        party(gm)
        party(gm, "port")
        token = set_scope("forum:second")
        try:
            party(gm)
        finally:
            reset_scope(token)
        if way == "sheet":
            assert json.loads(gm.gm_hero("bay", "Sailor", "Sky"))["revision"] == 2
        else:
            hero = "Iris" if way == "lead" else "Ari"
            gm.panel_action(
                "bay", 1, "edit", {"op": "rename", "hero": hero, "first": "Sky"}
            )
        assert gm._read("bay")["turn"] == 2
    with open_party(tmp_path) as (gm, _):
        expected = ["Ari", "Sky", "Ari"] if way == "lead" else ["Sky", "Iris", "Sky"]
        assert focus(gm) == expected
        assert focus(gm, "port") == ["Ari", "Iris", "Ari"]
        token = set_scope("forum:second")
        try:
            assert focus(gm) == ["Ari", "Iris", "Ari"]
        finally:
            reset_scope(token)
        gm.rewind("bay", 2)
        assert focus(gm) == ["Ari", "Iris", "Ari"]


@pytest.mark.parametrize("replacement", [None, "look"])
def test_branch_drops_removed_hero_and_remaps_surviving_player(tmp_path, replacement):
    with open_party(tmp_path) as (gm, _):
        party(gm)
        gm.gm_hero("bay", "Sailor", "Sky")
        gm.gm_hero("bay", "Ranger", "Ari")
        gm.focus_hero("bay", "deck", "two", "Ari", 3)
        gm.focus_hero("bay", "hall", "one", "Sky", 3)
        assert focus(gm) == ["Sky", "Iris", "Ari"]
        gm.rewind("bay", 3, replacement, steps=2)
        assert focus(gm) == ["Ari", "Iris", ""]
        assert gm._read("bay")["heroes"]["Ari"]["player"] == "Sailor"
        gm.gm_hero("bay", "Newcomer", "Sky")
        assert focus(gm) == ["Ari", "Iris", ""]


def test_failed_focus_update_rolls_back_the_rename_and_snapshot(tmp_path):
    with open_party(tmp_path) as (gm, _):
        party(gm)
        gm.db.execute("""CREATE TRIGGER refuse_seat BEFORE UPDATE ON gm_player_focus
            BEGIN SELECT RAISE(ABORT, 'cannot write focus'); END""")
        old = gm._read_snapshot("bay")
        with pytest.raises(sqlite3.IntegrityError, match="cannot write focus"):
            gm.gm_hero("bay", "Sailor", "Sky")
        assert gm._read_snapshot("bay") == old
        assert focus(gm) == ["Ari", "Iris", "Ari"]
        assert gm.db.execute("SELECT count(*) FROM gm_snapshots").fetchone()[0] == 1


def test_unrelated_world_update_does_not_change_any_seat(tmp_path):
    with open_party(tmp_path) as (gm, _):
        party(gm)
        gm.db.execute("""CREATE TRIGGER refuse_seat BEFORE UPDATE ON gm_player_focus
            BEGIN SELECT RAISE(ABORT, 'unexpected seat change'); END""")
        assert json.loads(gm.gm_note("bay", "Clouds"))["revision"] == 2
        assert json.loads(gm.gm_hero("bay", "Guest", "Vera"))["revision"] == 3
        assert focus(gm) == ["Ari", "Iris", "Ari"]
