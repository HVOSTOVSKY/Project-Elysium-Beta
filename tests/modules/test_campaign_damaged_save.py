"""An unreadable current world must not hide other games or lose its own history."""

import json
from contextlib import contextmanager

import pytest
from test_campaign_resume import open_party

from ely.core.scope import reset_scope, reset_session, set_scope, set_session


def world(gm):
    return gm.db.execute(
        "SELECT CAST(world AS BLOB) FROM gm_campaign WHERE scope='default' AND campaign='bay'"
    ).fetchone()[0]


def replace(gm, value):
    with gm.db.transaction():
        assert (
            gm.db.execute(
                "UPDATE gm_campaign SET world=CAST(? AS TEXT) WHERE scope='default' AND campaign='bay'",
                (value,),
            ).rowcount
            == 1
        )


@contextmanager
def selected(tmp_path):
    token = set_session("voyage")
    try:
        with open_party(tmp_path) as (gm, web):
            gm.gm_create("island", "Island", "Fish", "Jo")
            gm.gm_create("bay", "Harbour", "Find a pilot", "Iris")
            assert json.loads(gm.gm_select("bay"))["campaign"] == "bay"
            assert json.loads(gm.gm_act("bay", "wait 1m", 0))["revision"] == 1
            yield gm, web, world(gm)
    finally:
        reset_session(token)


@pytest.mark.parametrize(
    "damage",
    [
        lambda _: b"{private-text",
        lambda _: b"\xff",
        lambda _: b"null",
        lambda _: b"[]",
        lambda _: b"{}",
        lambda _: b"[" * 2000 + b"]" * 2000,
        lambda s: json.dumps(dict(s, turn=0)),
        lambda s: json.dumps(dict(s, hour="6")),
        lambda s: json.dumps(dict(s, created_at=[])),
        lambda s: json.dumps(dict(s, history=[None])),
        lambda s: json.dumps(dict(s, bag=None)),
        lambda s: json.dumps(dict(s, title="\ud800")),
    ],
    ids=[
        "partial",
        "utf8",
        "null",
        "array",
        "empty",
        "deep",
        "revision",
        "clock",
        "timestamp",
        "history",
        "inventory",
        "unicode",
    ],
)
def test_list_and_session_survive_one_bad_world(tmp_path, damage):
    with selected(tmp_path) as (gm, web, original):
        replace(gm, damage(json.loads(original)))
        before = world(gm)
        data = web.game_parties()
        assert data["selected"] == gm.selected_campaign() == ""
        parties = {p["key"]: p for p in data["parties"]}
        assert set(parties) == {"bay", "island"}
        warning = parties["bay"]
        assert warning["unavailable"] is True
        assert "unavailable" not in parties["island"]
        assert warning["title"] == "Unable to read save"
        assert not warning["at_table"] and warning["hero"] and warning["turn"] == 1
        assert "private-text" not in str(data)
        assert parties["island"]["hero"] == "Jo"
        assert (
            json.loads(gm.session_gm_note("Don't redirect"))["error"]
            == "select_campaign"
        )
        assert web.game_state("island")["revision"] == 0
        assert json.loads(gm.gm_act("island", "wait 1m", 0))["revision"] == 1
        assert world(gm) == before
        replace(gm, original)
        assert gm.selected_campaign() == "bay"
        assert web.game_state("bay")["revision"] == 1
        assert gm.can_undo("bay", 1)
        assert all("unavailable" not in row for row in web.game_parties()["parties"])


@pytest.mark.parametrize("raw", [b"[]", b"{", b"\xff"])
def test_invalid_is_not_missing_and_cannot_be_overwritten(tmp_path, raw):
    with selected(tmp_path) as (gm, web, original):
        replace(gm, raw)
        invalid = {"error": "invalid"}
        assert web.game_state("bay") == invalid
        assert web.game_history("bay") == invalid
        assert web.game_journal("bay", 2, 1) == invalid
        assert json.loads(gm.gm_state("bay")) == invalid
        assert json.loads(gm.gm_act("bay", "wait 2m", 1)) == invalid
        assert json.loads(gm.play("bay", "Go", 1)) == invalid
        assert json.loads(gm.gm_narrate("bay")) == invalid
        assert json.loads(gm.retry_narration("bay", 1)) == invalid
        assert json.loads(gm.gm_create("bay", "Replace", "Plot", "Jo")) == {
            "error": "exists"
        }
        with pytest.raises(ValueError, match="stale"):
            gm.rewind("bay", 1)
        assert world(gm) == raw
        assert web.game_state("deleted") == {"error": "missing"}
        assert json.loads(gm.gm_select("island"))["campaign"] == "island"
        replace(gm, original)
        assert gm.selected_campaign() == "island"
        gm.rewind("bay", 1)
        assert web.game_state("bay")["revision"] == 2


def test_same_key_in_another_scope_and_old_formats_remain_available(tmp_path):
    with selected(tmp_path) as (gm, web, original):
        replace(gm, b"{")
        token = set_scope("telegram:72")
        try:
            gm.gm_create("bay", "River", "Sail", "Kai")
            gm.gm_select("bay")
            assert gm.selected_campaign() == "bay"
            assert web.game_parties()["parties"][0]["hero"] == "Kai"
        finally:
            reset_scope(token)
        gm.gm_start("classic", "Sam", "medic")
        gm.create_world("waiting", "Depot", awaiting_hero=True)
        parties = {p["key"]: p for p in web.game_parties()["parties"]}
        assert parties["waiting"]["hero"] == ""
        assert parties["classic"]["hero"] == "Sam"
        assert web.game_state("classic")["revision"] == 0
        replace(gm, json.dumps(json.loads(original), indent=2))
        assert json.loads(gm.gm_act("bay", "wait 2m", 1))["revision"] == 2


def test_pending_review_cannot_rewrite_unreadable_world(tmp_path):
    with selected(tmp_path) as (gm, _, original):
        with gm.db.transaction():
            gm.db.execute(
                "INSERT INTO gm_canon_review VALUES('default','bay',1,'[]',10)"
            )
        replace(gm, b"{")
        assert json.loads(gm.reviews.rewrite("bay", 1)) == {"error": "invalid"}
        assert not gm._scenes_running and world(gm) == b"{"
        replace(gm, original)
        assert gm.db.execute("SELECT count(*) FROM gm_canon_review").fetchone()[0] == 1


def test_move_receipt_is_unconfirmed_until_world_can_be_read(tmp_path):
    with selected(tmp_path) as (gm, web, _):
        token = "ab" * 16
        move = {
            "party": "bay",
            "text": "wait 1h",
            "hero": "Iris",
            "revision": 1,
            "move_id": token,
            "created": gm._read("bay")["created_at"],
        }
        assert web.game_say(move)["revision"] == 2
        original = world(gm)
        replace(gm, b"\xff")
        assert gm.move_revision("bay", token) is None
        with pytest.raises(ValueError, match="stale"):
            web.game_say(move)
        assert world(gm) == b"\xff"
        replace(gm, original)
        assert gm.move_revision("bay", token) == 2


def test_recap_does_not_read_an_unusable_world(tmp_path):
    from plugins.gm.recap import before_move

    with selected(tmp_path) as (gm, _, _):
        replace(gm, b"{")
        assert before_move(gm, "bay", 1, "Iris") == []


@pytest.mark.parametrize("field", ["history", "pending_scene", "npcs", "location"])
def test_incomplete_scene_is_refused_before_projection(tmp_path, field):
    with selected(tmp_path) as (gm, web, original):
        state = json.loads(original)
        if field == "history":
            del state["history"][0]["action"]
        elif field == "pending_scene":
            state[field] = []
        else:
            del state[field]
        replace(gm, json.dumps(state))
        assert web.game_parties()["selected"] == ""
        assert web.game_state("bay") == {"error": "invalid"}
        assert web.game_journal("bay", 2, 1) == {"error": "invalid"}


def test_reopening_broken_selection_keeps_its_bookmark_without_redirecting_moves(
    tmp_path,
):
    with selected(tmp_path) as (gm, _, original):
        replace(gm, b"{")
        assert json.loads(gm.gm_select("bay")) == {"error": "invalid"}
        assert json.loads(gm.gm_story("bay")) == {"error": "invalid"}
        assert json.loads(gm.gm_note("bay", "Unreadable")) == {"error": "invalid"}
        replace(gm, original)
        assert gm.selected_campaign() == "bay"
        assert json.loads(gm.gm_select("island"))["campaign"] == "island"
        replace(gm, b"{")
        assert json.loads(gm.gm_select("bay")) == {"error": "invalid"}
        assert not gm.selected_campaign()
        assert (
            json.loads(gm.session_gm_note("No redirect"))["error"] == "select_campaign"
        )
        assert gm._read("island")["turn"] == 0


def test_text_lifetime_is_not_a_timestamp_or_a_match_for_old_actions(tmp_path):
    with selected(tmp_path) as (gm, web, original):
        state = dict(json.loads(original), created_at="next-game")
        replace(gm, json.dumps(state))
        with gm.db.transaction():
            gm.db.execute("DELETE FROM gm_activity WHERE campaign='bay'")
        entries = web.game_parties()
        assert entries["selected"] == ""
        assert web.game_state("bay")["revision"] == 1
        party = next(p for p in entries["parties"] if p["key"] == "bay")
        assert party["last"] == 0 and party["hero"] == "Iris"
        assert not gm.can_undo("bay", 1)
        assert json.loads(gm.gm_select("bay"))["campaign"] == "bay"
        assert gm.selected_campaign() == "bay"


@pytest.mark.parametrize(
    "damage",
    [
        {"history": [], "pending_scene": {"turn": 1}},
        {"pending_scene": {"turn": True}},
        {"pending_scene": {"turn": 0}},
        {"pending_scene": {"turn": 1, "observe": "false"}},
        {"pending_scene": {"turn": 1, "progress": "false"}},
    ],
    ids=["missing-action", "boolean-turn", "wrong-turn", "observe", "progress"],
)
def test_incomplete_pending_scene_never_runs_the_narrator(tmp_path, damage):
    from types import SimpleNamespace
    from unittest.mock import Mock

    with selected(tmp_path) as (gm, web, original):
        narrator = Mock(return_value={"narration": "The ferry is back."})
        gm.ctx.llm = SimpleNamespace(chat_json=narrator)
        replace(gm, json.dumps({**json.loads(original), **damage}))
        before = world(gm)
        assert json.loads(gm.retry_narration("bay", 1)) == {"error": "invalid"}
        narrator.assert_not_called()
        assert web.game_state("bay") == {"error": "invalid"}
        assert web.game_state("island")["revision"] == 0
        assert world(gm) == before

        # Old pending scenes did not require observation or progress flags.
        replace(gm, json.dumps({**json.loads(original), "pending_scene": {"turn": 1}}))
        assert web.game_state("bay")["scene_retry"]
        result = json.loads(gm.retry_narration("bay", 1))
        assert result["revision"] == 1 and result["narration"] == "The ferry is back."
        narrator.assert_called_once()
