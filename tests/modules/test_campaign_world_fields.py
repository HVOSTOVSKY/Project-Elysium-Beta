"""Validate the saved inputs of a turn before updating the world or its side tables."""

import json

import pytest
from test_campaign_damaged_save import replace, world
from test_campaign_resume import open_party


def records(gm):
    return {
        table: [
            tuple(row) for row in gm.db.execute(f"SELECT * FROM {table} ORDER BY rowid")
        ]
        for table in (
            "gm_campaign",
            "gm_activity",
            "gm_move_receipts",
            "gm_snapshots",
            "gm_journal",
        )
    }


@pytest.mark.parametrize(
    "field,value",
    [
        ("bleed", None),
        ("illness", None),
        ("reputation", None),
        ("role", None),
        ("places", None),
        ("coins", None),
        ("xp", None),
        ("level", None),
        ("hunger", None),
        ("custody", None),
        ("last", None),
        ("wounds", None),
        ("bleed", "1"),
        ("wounds", {}),
        ("xp", False),
        ("places", [{}]),
        ("custody", "false"),
        ("role", []),
        ("last", 1),
        ("seed", {}),
    ],
)
def test_unreadable_open_turn_cannot_commit_then_fail(tmp_path, field, value):
    with open_party(tmp_path) as (gm, web):
        gm.gm_create("bay", "Harbour", "Sail", "Iris")
        gm.gm_create("island", "Island", "Fish", "Jo")
        original = world(gm)
        bad = json.loads(original)
        if value is None:
            del bad[field]
        else:
            bad[field] = value
        replace(gm, json.dumps(bad))
        before = records(gm)
        assert json.loads(gm.gm_act("bay", "wait 1m", 0)) == {"error": "invalid"}
        assert json.loads(gm.gm_note("bay", "Map")) == {"error": "invalid"}
        assert records(gm) == before
        assert web.game_state("bay") == {"error": "invalid"}
        assert web.game_state("island")["hero"]["name"] == "Jo"
        assert {p["key"] for p in web.game_parties()["parties"]} == {"bay", "island"}
        replace(gm, original)
        assert json.loads(gm.gm_act("bay", "wait 1m", 0))["revision"] == 1


@pytest.mark.parametrize(
    "change",
    [
        {"bag": {"bandage": 1}},
        {"factions": {"ward": 0}},
        {"enemy": {}},
        {"enemy": {"kind": "hound", "hp": 3, "dc": "12", "damage": 3}},
        {"exhaustion": []},
        {"wounds": {}},
        {"weapon": None},
        {"danger": "3"},
        {"market_price": 1},
        {"revision": 3},
    ],
)
def test_classic_card_and_turn_require_playable_state(tmp_path, change):
    with open_party(tmp_path) as (gm, web):
        gm.gm_start("bay", "Iris", "medic")
        original = world(gm)
        replace(gm, json.dumps(json.loads(original) | change))
        before = records(gm)
        assert web.game_state("bay") == {"error": "invalid"}
        assert json.loads(gm.gm_act("bay", "rest", 0)) == {"error": "invalid"}
        assert records(gm) == before
        replace(gm, original)
        assert json.loads(gm.gm_act("bay", "rest", 0))["revision"] == 1


def test_legacy_clock_and_identity_open_without_rewriting_and_survive_undo(tmp_path):
    with open_party(tmp_path) as (gm, _):
        gm.gm_create("bay", "Harbour", "Sail", "Iris")
        state = json.loads(world(gm))
        for key in ("created_at", "minute", "seed"):
            state.pop(key)
        replace(gm, json.dumps(state, indent=2))
        raw = world(gm)
    with open_party(tmp_path) as (gm, web):
        assert web.game_state("bay")["revision"] == 0
        assert world(gm) == raw
        assert json.loads(gm.gm_act("bay", "wait 1m", 0))["minute"] == 1
    with open_party(tmp_path) as (gm, web):
        assert json.loads(gm.rewind("bay", 1))["revision"] == 2
        assert web.game_state("bay")["revision"] == 2
        assert json.loads(gm.gm_act("bay", "wait 2m", 2))["minute"] == 2


@pytest.mark.parametrize("key", ["name", "bag", "nested"])
def test_duplicate_json_fields_never_choose_a_winner(tmp_path, key):
    with open_party(tmp_path) as (gm, web):
        gm.gm_create("bay", "Harbour", "Sail", "Iris")
        original = world(gm)
        prefix = {
            "name": b'"name": "Other",',
            "bag": b'"bag": {"keepsake": 2},',
            "nested": b'"extra": {"token": 0, "token": 1},',
        }[key]
        bad = b"{" + prefix + original[1:]
        replace(gm, bad)
        assert web.game_state("bay") == {"error": "invalid"}
        assert json.loads(gm.gm_act("bay", "wait 1m", 0)) == {"error": "invalid"}
        assert world(gm) == bad
        replace(gm, original)
        assert json.loads(gm.gm_act("bay", "wait 1m", 0))["revision"] == 1
        saved = world(gm)
        with gm.db.transaction():
            gm.db.execute("UPDATE gm_snapshots SET world=CAST(? AS TEXT)", (bad,))
        assert not gm.can_undo("bay", 1)
        with pytest.raises(ValueError, match="no matching snapshot"):
            gm.rewind("bay", 1)
        assert world(gm) == saved
