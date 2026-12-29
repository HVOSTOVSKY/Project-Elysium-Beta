"""Check goal-directed stories, open campaigns and independent travel rules."""

import json
from types import SimpleNamespace

import pytest

from ely.conversation import campaign
from ely.core.store import Store
from ely.i18n import LANGUAGES, pack
from plugins.gm.plugin import GameMaster


@pytest.fixture
def gm(tmp_path):
    game = GameMaster()
    game.setup(
        SimpleNamespace(
            store=Store(tmp_path / "campaign.db"), cfg=SimpleNamespace(locale="en")
        )
    )
    try:
        yield game
    finally:
        game.db.close()


def current(gm):
    return json.loads(gm.gm_state("bay"))


def edit(gm, op, value):
    revision = current(gm)["revision"]
    gm.panel_action("bay", revision, "edit", {"op": op, "value": value})
    state = current(gm)
    assert state["revision"] == revision + 1
    return state


def test_story_and_travel_can_be_configured_independently(gm):
    opening = json.loads(
        gm.gm_create(
            "bay", "Port", "Fog", "Kai", freeplay=False, objective="Light the beacon"
        )
    )
    assert opening["map_free"] and not opening["freeplay"]
    assert "Light the beacon" in opening["story_line"]
    assert opening["premise"] == "Fog"
    assert json.loads(gm.gm_act("bay", "travel Dock", 0))["location"] == "Dock"
    state = edit(gm, "map_free", False)
    assert state["objective"] == "Light the beacon"
    gm.gm_freeplay("bay", True)
    assert current(gm)["freeplay"] and not current(gm)["map_free"]
    assert "Light the beacon" not in current(gm)["story_line"]
    assert json.loads(gm.gm_act("bay", "travel Inn", 3))["error"] == "illegal"
    restored = edit(gm, "story_mode", False)
    assert restored["objective"] == "Light the beacon"
    assert not restored["map_free"]
    gm.gm_place("bay", "Dock", ways="Inn")
    assert json.loads(gm.gm_act("bay", "travel Inn", 5))["location"] == "Inn"


def test_legacy_save_preserves_old_travel_rule_on_mode_change_and_undo(gm):
    gm.gm_create("bay", "Port", "Recover chart")
    old = gm._read("bay")
    old["freeplay"] = False
    for key in ("map_free", "objective"):
        old.pop(key, None)
    with gm.db.transaction():
        gm.db.execute("UPDATE gm_campaign SET world=?", (json.dumps(old),))
    assert current(gm)["objective"] == "Recover chart"
    assert not edit(gm, "story_mode", True)["map_free"]
    undone = json.loads(gm.rewind("bay", 1))
    assert not undone["freeplay"] and not undone["map_free"]
    assert json.loads(gm.gm_act("bay", "travel Inn", 2))["error"] == "illegal"


def test_goal_edit_is_atomic_and_end_can_be_undone_even_with_closed_scene(gm):
    gm.gm_create("bay", "Port", "Fog")
    for op, value in (
        ("story_mode", "yes"),
        ("story_goal", "  "),
        ("story_goal", 12),
        ("story_end", ""),
        ("story_goal", "a" * 1601),
    ):
        with pytest.raises(ValueError):
            edit(gm, op, value)
        assert current(gm)["revision"] == 0
    state = edit(gm, "story_goal", "Save ship")
    assert state["objective"] == "Save ship" and not state["freeplay"]
    with pytest.raises(ValueError):
        gm.panel_action("bay", 0, "edit", {"op": "story_end", "value": "Wrong"})
    assert not current(gm)["ended"]
    closed = json.loads(gm.gm_act("bay", "scene закрыть|Sunset", 1))
    assert not closed["ended"]
    end = edit(gm, "story_end", "Ship reached port")
    assert end["ended"] == "Ship reached port" and not end["actions"]
    assert "Ship reached port" in end["story_line"]
    assert end["scene"]["итог"] == "Sunset"
    assert end["simulation"]["minutes"] == closed["simulation"]["minutes"]
    assert json.loads(gm.gm_act("bay", "look", 3))["error"] == "illegal"
    assert json.loads(gm.rewind("bay", 3))["objective"] == "Save ship"
    assert not current(gm)["ended"] and "look" in current(gm)["actions"]


@pytest.mark.parametrize("locale", LANGUAGES)
def test_chat_opening_switch_end_and_rewind(gm, locale):
    gm.setup(SimpleNamespace(store=gm.ctx.store, cfg=SimpleNamespace(locale=locale)))
    labels = pack(locale)["game"]

    def chat(s):
        return campaign(gm, s, labels)

    assert "Return the bell" in chat(
        "new bay | Port | Fog | Kai | Quiet | Summer | Return the bell"
    )
    assert current(gm)["objective"] == "Return the bell"
    assert "Return the bell" in chat("story bay")
    chat("story bay free")
    assert current(gm)["freeplay"] and current(gm)["map_free"]
    assert "Rescue Finn" in chat("story bay goal Rescue Finn")
    assert "Finn escaped" in chat("do bay finish Finn escaped")
    assert current(gm)["ended"] == "Finn escaped"
    assert "Rescue Finn" in chat("undo bay")
    assert not current(gm)["ended"]


def test_narrator_receives_mode_and_goal_even_when_world_is_trimmed(gm):
    calls = []

    def respond(messages, schema, **kwargs):
        calls.append((messages[0]["content"], json.loads(messages[-1]["content"])))
        return {"narration": "Clear sky."}

    gm.ctx.llm = SimpleNamespace(chat_json=respond)
    gm.gm_create("bay", "Port", "Fog")
    gm.gm_narrate("bay")
    assert "quiet" in calls[-1][0].lower() and calls[-1][1]["freeplay"]
    edit(gm, "story_goal", "Deliver the map")
    state = gm._read("bay")
    state["bag"].update({f"Crate {i}": 1 for i in range(1600)})
    with gm.db.transaction():
        gm.db.execute("UPDATE gm_campaign SET world=?", (json.dumps(state),))
    assert len(gm.gm_story("bay")) > 14000
    gm.gm_narrate("bay")
    prompt, record = calls[-1]
    assert "bag" not in record and not record["freeplay"]
    assert record["objective"] == "Deliver the map"
    assert "victory" in prompt.lower()
    edit(gm, "story_end", "Map delivered")
    gm.gm_narrate("bay")
    assert "epilogue" in calls[-1][0].lower()


def test_quiet_turn_only_sends_matching_scene_rules(gm):
    calls = []

    def record(messages, schema, **kwargs):
        calls.append((messages[0]["content"], json.loads(messages[-1]["content"])))
        return {"narration": "A pennant snaps in the wind."}

    gm.ctx.llm = SimpleNamespace(chat_json=record)
    gm.gm_create("bay", "Port", "A brass compass", "Iris")
    gm.gm_narrate("bay")
    rules, data = calls[-1]
    assert data["premise"] == "A brass compass"
    assert "Never call tools" in rules and "game clock" in rules
    assert "unknown speech" in rules and "player" in rules and "quiet turn" in rules
    for unrelated in ("simulation.broadcast", "work_scene", "pet is present", "Harvest",
                      "simulation.family", "calendar_actions", "simulation.dilemmas", "after_break"):
        assert unrelated not in rules


def test_narrator_keeps_special_rules_for_live_features_and_never_embeds_names(gm, monkeypatch):
    gm.gm_create("bay", "Port", "A brass compass", "Iris")
    story = json.loads(gm.gm_story("bay"))
    story.update(work_scene={"episode": "UnsafeExample"}, pet={"name": "UnsafeExample"},
                 harvest={"crop": "UnsafeExample"}, calendar_actions=["UnsafeExample"])
    story["simulation"].update(company=[], meetings={"UnsafeExample": {"hero_knows": False}},
                               family={"member": "UnsafeExample"}, broadcast={"viewers": 3},
                               dilemmas=["UnsafeExample"], absent=["UnsafeExample"])
    monkeypatch.setattr(gm, "gm_story", lambda *a: json.dumps(story))
    calls = []

    def record(messages, schema, **kwargs):
        calls.append(messages)
        return {"narration": "A gull glides overhead."}

    gm.ctx.llm = SimpleNamespace(chat_json=record)
    gm.gm_narrate("bay")
    rules = calls[-1][0]["content"]
    assert "UnsafeExample" not in rules and "UnsafeExample" in calls[-1][-1]["content"]
    for required in ("simulation.broadcast", "work_scene", "pet is present", "Harvest",
                     "simulation.family", "calendar_actions", "simulation.dilemmas",
                     "empty list means nobody", "hero_knows", "simulation.absent"):
        assert required in rules
