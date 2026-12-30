"""A failed local response must not consume the player's save slot or move ID."""

import json

import pytest
from test_campaign_resume import open_party
from test_campaign_world_fields import records

from plugins.gm import plugin


def fail(*args, **kwargs):
    raise ValueError("cannot build game card")


@pytest.mark.parametrize("classic", [True, False])
def test_failed_first_card_does_not_reserve_a_name(tmp_path, monkeypatch, classic):
    with open_party(tmp_path) as (gm, web):

        def create():
            if classic:
                return gm.gm_start("bay", "Iris", "medic")
            return gm.gm_create("bay", "Harbour", "Sail", "Iris")

        before = records(gm)
        with monkeypatch.context() as patch:
            patch.setattr(plugin, "card", fail)
            with pytest.raises(ValueError, match="cannot build game card"):
                create()
        assert records(gm) == before
        assert not web.game_parties()["parties"]
        assert json.loads(create())["revision"] == 0


@pytest.mark.parametrize("outer", [False, True])
def test_manual_turn_retry_after_failed_card(tmp_path, monkeypatch, outer):
    from contextlib import nullcontext

    with open_party(tmp_path) as (gm, _):
        gm.gm_create("bay", "Harbour", "Sail", "Iris")
        created = gm._read("bay")["created_at"]
        move = "a" * 32
        before = records(gm)
        with gm.db.transaction("caller") if outer else nullcontext():
            with monkeypatch.context() as patch:
                patch.setattr(plugin, "card", fail)
                with pytest.raises(ValueError, match="cannot build game card"):
                    with gm.submitting("bay", move, created, 0):
                        gm.gm_act("bay", "wait 3m", 0)
            assert records(gm) == before
        assert gm.move_revision("bay", move) is None
    with open_party(tmp_path) as (gm, web):
        with gm.submitting("bay", move, created, 0):
            assert json.loads(gm.gm_act("bay", "wait 3m", 0))["revision"] == 1
        assert gm.move_revision("bay", move) == 1
        with (
            pytest.raises(ValueError, match="stale"),
            gm.submitting("bay", move, created, 1),
        ):
            pytest.fail("move id replayed")
        assert gm._read("bay")["minute"] == 3
        assert web.game_state("bay")["can_undo"]
