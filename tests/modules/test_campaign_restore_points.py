"""Keep the live table usable when an older rollback record is damaged."""

import json
from unittest.mock import Mock

import pytest
from test_campaign_album_wait import SAIL, attach, pending
from test_campaign_resume import begin, open_party

from ely.core.scope import current_scope


def damage(gm, revision, raw):
    assert (
        gm.db.execute(
            "UPDATE gm_snapshots SET world=? WHERE scope=? AND campaign=? AND revision=?",
            (raw, current_scope(), "bay", revision),
        ).rowcount
        == 1
    )
    gm.db.commit()


def records(gm):
    return [
        tuple(row)
        for row in gm.db.execute(
            "SELECT revision,world FROM gm_snapshots WHERE scope=? AND campaign=? ORDER BY revision",
            (current_scope(), "bay"),
        )
    ]


def play(gm):
    gm.gm_create("bay", "Quay", "Pilot", "Iris")
    for i in range(4):
        assert json.loads(gm.gm_act("bay", "wait 1m", i))["revision"] == i + 1


@pytest.mark.parametrize("raw", ["{", "null", "[]", b"\xff", "[" * 2000])
def test_only_the_contiguous_recent_points_survive(tmp_path, raw):
    with open_party(tmp_path) as (gm, _):
        play(gm)
        damage(gm, 2, raw)
        original = gm._read("bay")
        saved = records(gm)
    with open_party(tmp_path) as (gm, web):
        panel = web.game_state("bay")
        assert [p["revision"] for p in panel["snapshots"]] == [4, 3]
        assert panel["can_undo"]
        with pytest.raises(ValueError, match="no matching snapshot"):
            gm.rewind("bay", 4, steps=3)
        assert records(gm) == saved and gm._read("bay") == original
        gm.rewind("bay", 4, steps=2)
        assert gm._read("bay")["history"] == original["history"][:2]
        assert not web.game_state("bay")["can_undo"]
        assert json.loads(gm.gm_act("bay", "look", 5))["revision"] == 6
        assert [p["revision"] for p in gm.snapshots("bay", 6)] == [6]


@pytest.mark.parametrize(
    "change",
    [
        {"turn": True},
        {"turn": 4},
        {"turn": -1},
        {"location": None},
        {"hour": "bad"},
        {"minute": "bad"},
        {"history": [{"turn": 1234}]},
        {"bag": []},
        {"title": 2},
        {"turn": 1},
        {"history": [{"action": None}]},
        {"npcs": [0]},
        {"history": [7]},
        {"ledger": []},
        {"heroes": {"Kai": None}},
        {"mode": "classic"},
        {"seed": "other"},
        {"created_at": 1},
    ],
)
def test_restore_and_rewrite_cannot_replace_the_live_world(tmp_path, change):
    with open_party(tmp_path) as (gm, web):
        play(gm)
        prior = json.loads(records(gm)[-1][1])
        damage(gm, 4, json.dumps(prior | change))
        original = gm._read_snapshot("bay")
        saved = records(gm)
        for replacement in (None, "look"):
            with pytest.raises(ValueError, match="no matching snapshot"):
                gm.rewind("bay", 4, replacement)
            assert gm._read_snapshot("bay") == original and records(gm) == saved
        assert not web.game_state("bay")["can_undo"]


def test_bad_point_does_not_abort_a_pending_album_turn(tmp_path, monkeypatch):
    with open_party(tmp_path) as (gm, _):
        attach(gm, tmp_path, monkeypatch, [])
        draft = pending(gm, "idle")
        damage(gm, 1, "{")
        assert json.loads(gm.gm_note("bay", "Map"))["revision"] == 3
        gm.rewind("bay", 3)
        assert draft["id"] in {frame["id"] for frame in gm._album("bay")["queue"]}


@pytest.mark.parametrize("raw", ["{", "null", "foreign", "valid"])
def test_retry_uses_only_the_same_partys_valid_recap(tmp_path, raw):
    with open_party(tmp_path) as (gm, _):
        begin(gm)
        assert json.loads(gm.gm_act("bay", "wait 1m", 1))["revision"] == 2
        assert gm.db.execute(
            "UPDATE gm_activity SET ts=1 WHERE campaign='bay'"
        ).rowcount
        assert json.loads(gm.gm_act("bay", "look", 2))["scene_retry"]
        if raw == "foreign":
            prior = json.loads(records(gm)[-1][1])
            raw = json.dumps(prior | {"created_at": 1, "title": "Other table"})
        if raw != "valid":
            damage(gm, 3, raw)
        original = gm._read("bay")["history"]
    chat = Mock(return_value={"narration": SAIL})
    with open_party(tmp_path, chat) as (gm, _):
        assert json.loads(gm.retry_narration("bay", 3))["narration"] == SAIL
        prompt = json.loads(chat.call_args.args[0][-1]["content"])
        assert ("after_break" in prompt) == (raw == "valid")
        assert len(gm._read("bay")["history"]) == len(original)
        assert gm._read("bay")["turn"] == 3


def test_failed_projection_leaves_the_live_world_and_undo_list_intact(
    tmp_path, monkeypatch
):
    from plugins.gm import campaigns

    def unavailable(*args, **kwargs):
        raise ValueError("unreadable party")

    with open_party(tmp_path) as (gm, _):
        play(gm)
        original = gm._read_snapshot("bay")
        saved = records(gm)
        monkeypatch.setattr(campaigns, "view", unavailable)
        with pytest.raises(ValueError, match="unreadable party"):
            gm.rewind("bay", 4)
        assert gm._read_snapshot("bay") == original and records(gm) == saved


@pytest.mark.parametrize(
    "bad_field",
    [
        {"actor": []},
        {"text": {}},
        {"minute": "?"},
        {"hour": False},
        {"turn": 0},
        {"turn": 1},
        {"turn": 2},
        {"turn": True},
        {"turn": None},
        {"text": None},
    ],
)
def test_damaged_history_never_becomes_the_current_journal(tmp_path, bad_field):
    with open_party(tmp_path) as (gm, _):
        play(gm)
        prior = json.loads(records(gm)[-1][1])
        entry = prior["history"][-1]
        entry.update(bad_field)
        for key, value in bad_field.items():
            if value is None:
                del entry[key]
        damage(gm, 4, json.dumps(prior))
        saved = records(gm)
        current = gm._read_snapshot("bay")[0]
    with open_party(tmp_path) as (gm, web):
        assert not web.game_state("bay")["can_undo"]
        assert not gm.can_undo("bay", 4)
        for replacement in (None, "look"):
            with pytest.raises(ValueError, match="no matching snapshot"):
                gm.rewind("bay", 4, replacement)
            assert gm._read_snapshot("bay")[0] == current
            assert records(gm) == saved
        assert json.loads(gm.gm_story("bay"))["turn"] == 4
        page = gm.journal_page("bay", 5, 4)
        assert [row["turn"] for row in page["entries"]] == [4, 3, 2, 1]
        assert json.loads(gm.gm_act("bay", "look", 4))["revision"] == 5
        assert [row["revision"] for row in gm.snapshots("bay", 5)] == [5]


def test_history_gaps_and_table_entries_survive_repeated_rewinds(tmp_path):
    with open_party(tmp_path) as (gm, _):
        play(gm)
        gm.rewind("bay", 4, steps=2)
        assert json.loads(gm.gm_note("bay", "Map"))["revision"] == 6
        assert json.loads(gm.gm_act("bay", "look", 6))["revision"] == 7
        assert json.loads(gm.gm_act("bay", "look", 7))["revision"] == 8
    with open_party(tmp_path) as (gm, _):
        gm.rewind("bay", 8)
        assert [r["turn"] for r in gm._read("bay")["history"]] == [1, 2, 6, 7]
        assert [r["turn"] for r in gm.journal_page("bay", 10, 9)["entries"]] == [7, 2, 1]
        gm.rewind("bay", 9, steps=2)
        assert [r["turn"] for r in gm._read("bay")["history"]] == [1, 2]


def test_can_undo_only_confirms_a_live_restore_point(tmp_path):
    with open_party(tmp_path) as (gm, web):
        play(gm)
        assert gm.can_undo("bay", 4) == web.game_state("bay")["can_undo"] is True
        assert not gm.can_undo("bay", 3)
        assert not gm.can_undo("bay", 4.0)
        assert not gm.can_undo("bay", True)
        damage(gm, 4, b"\xff")
        assert not gm.can_undo("bay", 4)
        assert not web.game_state("bay")["can_undo"]


@pytest.mark.parametrize("damage_kind", ["empty", "gap", "wrong_turn"])
def test_rewind_checks_the_previous_turns_before_pruning_the_archive(tmp_path, damage_kind):
    with open_party(tmp_path) as (gm, _):
        gm.gm_create("bay", "Quay", "Pilot", "Iris")
        for revision in range(75):
            result = json.loads(gm.gm_act("bay", "wait 1m", revision))
            assert result["revision"] == revision + 1
        prior = json.loads(records(gm)[-1][1])
        expected = gm._read_snapshot("bay")[0]
        archive = gm.journal_page("bay", 16, 75)
        assert len(archive["entries"]) == 15
        if damage_kind == "empty":
            prior["history"].clear()
        elif damage_kind == "gap":
            del prior["history"][25]
        else:
            prior["history"][0]["turn"] -= 1
        damage(gm, 75, json.dumps(prior))
        points = records(gm)
    with open_party(tmp_path) as (gm, web):
        for replacement in (None, "look"):
            with pytest.raises(ValueError, match="no matching snapshot"):
                gm.rewind("bay", 75, replacement)
            assert gm._read_snapshot("bay")[0] == expected
            assert records(gm) == points
            assert gm.journal_page("bay", 16, 75) == archive
        assert not web.game_state("bay")["can_undo"]


def test_empty_history_is_valid_when_rewinding_the_first_move_of_a_new_branch(tmp_path):
    with open_party(tmp_path) as (gm, _):
        gm.gm_create("bay", "Quay", "Pilot", "Iris")
        gm.gm_act("bay", "wait 1m", 0)
        gm.rewind("bay", 1)
        assert gm._read("bay")["history"] == []
        gm.gm_act("bay", "wait 1m", 2)
        gm.rewind("bay", 3)
        assert gm._read("bay")["history"] == []


@pytest.mark.parametrize("field", ["text", "action", "actor", "minute", "resolved"])
def test_same_turn_number_does_not_allow_replacing_a_retained_event(tmp_path, field):
    with open_party(tmp_path) as (gm, _):
        play(gm)
        point = json.loads(records(gm)[-1][1])
        change = 59 if field == "minute" else "Other"
        point["history"][1][field] = change
        damage(gm, 4, json.dumps(point))
        saved = gm._read_snapshot("bay")[0], records(gm)
    with open_party(tmp_path) as (gm, web):
        for replacement in (None, "look"):
            with pytest.raises(ValueError, match="no matching snapshot"):
                gm.rewind("bay", 4, replacement)
            assert (gm._read_snapshot("bay")[0], records(gm)) == saved
        assert not web.game_state("bay")["can_undo"]
        assert json.loads(gm.gm_act("bay", "look", 4))["revision"] == 5
        assert [r["revision"] for r in gm.snapshots("bay", 5)] == [5]
