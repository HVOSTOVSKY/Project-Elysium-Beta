"""A broken character must not overwrite their companion or enter an undo chain."""

import json

import pytest
from test_campaign_damaged_save import replace, selected, world
from test_campaign_restore_points import damage, records


def corrupt(state, case):
    member = state["heroes"]["Ari"]
    if case == "collision":
        member["name"] = "Iris"
    elif case == "alias":
        member["name"] = "Sky"
    elif case == "duplicate":
        state["heroes"]["Iris"] = dict(member, name="Iris")
    elif case == "missing-hp":
        del member["hp"]
    elif case == "bad-hp":
        state["hp"] = None
    elif case == "bad-bag":
        member["bag"] = None
    elif case == "bad-count":
        member["bag"]["ration"] = None
    elif case == "bad-text":
        member["backstory"] = "\ud800"
    elif case == "nan":
        member["hp"] = float("nan")
    elif case == "missing-mode":
        del state["mode"]
    elif case == "missing-premise":
        del state["premise"]
    else:
        raise AssertionError(case)
    return json.dumps(state)


@pytest.mark.parametrize(
    "case",
    [
        "collision",
        "alias",
        "duplicate",
        "missing-hp",
        "bad-hp",
        "bad-bag",
        "bad-count",
        "bad-text",
        "nan",
        "missing-mode",
        "missing-premise",
    ],
)
def test_hero_turn_cannot_change_a_broken_roster(tmp_path, case):
    with selected(tmp_path) as (gm, web, _):
        assert json.loads(gm.gm_hero("bay", "sailor", "Ari"))["revision"] == 2
        original = world(gm)
        replace(gm, corrupt(json.loads(original), case))
        broken = world(gm)
        points = records(gm)
        invalid = {"error": "invalid"}
        assert json.loads(gm._resolve_turn("bay", "wait 1m", 2, hero="Ari")) == invalid
        assert json.loads(gm.gm_note("bay", "Hold position")) == invalid
        assert web.game_state("bay") == invalid
        assert json.loads(gm.actor_state("bay", "Ari")) == invalid
        assert not gm.selected_campaign()
        assert world(gm) == broken and records(gm) == points
        assert web.game_state("island")["hero"]["name"] == "Jo"
        replace(gm, original)
        assert gm.selected_campaign() == "bay"
        assert (
            json.loads(gm._resolve_turn("bay", "wait 1m", 2, hero="Ari"))["revision"]
            == 3
        )
        restored = gm._read("bay")
        assert restored["name"] == "Iris"
        assert restored["heroes"]["Ari"]["player"] == "sailor"


@pytest.mark.parametrize("case", ["collision", "duplicate", "bad-bag", "missing-hp"])
def test_unusable_roster_stops_undo_before_it_replaces_the_live_party(tmp_path, case):
    with selected(tmp_path) as (gm, web, _):
        gm.gm_hero("bay", "sailor", "Ari")
        assert json.loads(gm.gm_act("bay", "wait 1m", 2))["revision"] == 3
        current = world(gm)
        damage(gm, 3, corrupt(json.loads(records(gm)[-1][1]), case))
        points = records(gm)
        assert web.game_state("bay")["snapshots"] == []
        for action in (None, "look"):
            with pytest.raises(ValueError, match="no matching snapshot"):
                gm.rewind("bay", 3, action)
            assert world(gm) == current and records(gm) == points


def test_escaped_unicode_and_zero_health_stay_playable(tmp_path):
    with selected(tmp_path) as (gm, web, _):
        gm.gm_hero("bay", "Sailor", "Ari")
        state = json.loads(world(gm))
        state["heroes"]["Ari"].update(backstory="Смотритель маяка 🌊", hp=0)
        serialized = json.dumps(state, ensure_ascii=True)
        assert "\\ud83c" in serialized
        replace(gm, serialized)
        assert web.game_state("bay")["revision"] == 2
        assert json.loads(gm.gm_act("bay", "wait 1m", 2))["revision"] == 3
        gm.rewind("bay", 3)
        actor = gm._read("bay")["heroes"]["Ari"]
        assert actor["hp"] == 0 and actor["backstory"] == "Смотритель маяка 🌊"
