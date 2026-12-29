"""Restore the player's last decision without reactivating old button tokens."""

import json
from types import SimpleNamespace

import pytest
from test_campaign_academy import select
from test_campaign_education import pick
from test_campaign_employment import act, contract, opened, restore, view


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_vacancies_return_after_undo_with_a_new_token(tmp_path, lang):
    with opened(tmp_path, lang) as gm:
        gm.gm_create("bay", "Quay", "A storm", "Iris")
        before = act(gm, "jobhunt")
        old = gm.panel_offers(before)["choice_card"]
        selected = {"tag": old["tag"], "index": 0}
        hire = gm.panel_command("bay", "choice_card", selected)
        hired = act(gm, hire)
        gm.rewind("bay", hired["revision"])
    with opened(tmp_path, lang) as gm:
        restored = view(gm)
        assert restored["revision"] > hired["revision"]
        assert not restored.get("job")
        card = gm.panel_offers(restored)["choice_card"]
        assert card["tag"] != old["tag"]
        with pytest.raises(ValueError):
            gm.panel_command("bay", "choice_card", selected)
        command = gm.panel_command(
            "bay", "choice_card", {"tag": card["tag"], "index": 0}
        )
        assert command == hire
        assert act(gm, command)["job"] == hired["job"]


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_secondary_hero_can_reconsider_a_withdrawal_after_undo(tmp_path, lang):
    restore(tmp_path, [])
    with opened(tmp_path, lang) as gm:
        select(gm, "medicine", "Kai")
        confirm = select(gm, "withdraw", "Kai")
        old = gm.panel_offers(confirm)["choice_card"]
        after = act(gm, pick(gm, old, "stay"), "Kai")
        gm.rewind("bay", after["revision"])
    with opened(tmp_path, lang) as gm:
        assert "choice_card" not in gm.panel_offers(view(gm))
        card = gm.panel_offers(view(gm, "Kai"))["choice_card"]
        assert [row["kind"] for row in card["варианты"]] == ["stay", "confirm_exit"]
        with pytest.raises(ValueError):
            pick(gm, old, "confirm_exit")
        result = act(gm, pick(gm, card, "confirm_exit"), "Kai")
        assert not result.get("academy")


def test_jobhunt_returns_only_after_the_restored_scene_finishes(tmp_path):
    with opened(tmp_path) as gm:
        gm.gm_create("bay", "Quay", "A storm", "Iris")
        gm.gm_mode("bay", "narrated")
        scene = json.loads(gm.gm_act("bay", "jobhunt", 1))
        assert scene["scene_retry"]
        gm.gm_act("bay", "look", 2)
        gm.gm_act("bay", "wait 1", 3)
        gm.rewind("bay", 4, steps=2)
    with opened(tmp_path) as gm:
        restored = view(gm)
        assert restored["scene_retry"] and restored["history"] == scene["history"]
        assert "choice_card" not in gm.panel_offers(restored)
        gm.ctx.llm = SimpleNamespace(
            chat_json=lambda *a, **kw: {"narration": "New jobs."}
        )
        assert json.loads(gm.retry_narration("bay", 2))["error"] == "stale"
        assert json.loads(gm.retry_narration("bay", 5))["revision"] == 5
        assert "choice_card" in gm.panel_offers(view(gm))
        act(gm, "look")
        later = act(gm, "wait 1")
        gm.rewind("bay", later["revision"])
        assert "choice_card" not in gm.panel_offers(view(gm))


def test_undo_keeps_the_narrators_work_cue_without_a_second_shift(tmp_path):
    restore(tmp_path, [contract("Nurse", when="14-17")], minute=12 * 60 + 29)
    with opened(tmp_path) as gm:
        shift = act(gm, "wait 14:00")
        cue = json.loads(gm.gm_story("bay"))["work_event"]
        after = act(gm, "look")
        assert "work_event" not in json.loads(gm.gm_story("bay"))
        gm.rewind("bay", after["revision"])
        assert view(gm)["history"] == shift["history"]
        assert json.loads(gm.gm_story("bay"))["work_event"] == cue


@pytest.mark.parametrize("elapsed", [0, 2, 3])
def test_undo_does_not_age_a_wound_by_the_discarded_turns(tmp_path, elapsed):
    with opened(tmp_path) as gm:
        gm.gm_create("bay", "Quay", "A storm", "Iris")
        injury = act(gm, "injury wrist|1")
        for _ in range(elapsed):
            act(gm, "look")
        direct = act(gm, "wait 6")
        illness = gm._read("bay")["illness"]
        assert bool(illness) == (elapsed == 3)
        act(gm, "look")
        discarded = act(gm, "look")
        gm.rewind("bay", discarded["revision"], steps=3)
        replay = act(gm, "wait 6")
        assert replay["revision"] > discarded["revision"]
        assert replay["wounds"] == injury["wounds"]
        assert gm._read("bay")["illness"] == illness
        assert replay["hp"] == direct["hp"]
