"""Only observed incidents in saved narration can create witness reports."""

import json
from types import SimpleNamespace

import pytest
from test_campaign_employment import opened


@pytest.fixture
def scene(tmp_path):
    with opened(tmp_path) as gm:
        gm.ctx.llm = None
        gm.gm_create("port", "Bay", "Meet the pilot", "Iris")
        for who in ("Jo", "Bo"):
            gm.gm_npc("port", who)
        gm.gm_npc("port", "Stone", who="Golem")
        gm.gm_npc("port", "Al", place="Hill")
        yield gm


def narrate(gm, prose, *, name="Iris", campaign="port"):
    gm.ctx.llm = SimpleNamespace(chat_json=lambda *a, **kw: {"narration": prose})
    rev = gm._read(campaign)["turn"]
    result = json.loads(gm._resolve_turn(campaign, "look", rev, hero=name, player_text="I step inside."))
    assert result.get("narration") == prose.partition("\nChoices:")[0], result.get("error")
    return result["simulation"]["rumors"]


@pytest.mark.parametrize(("language", "prose", "kind"), [
    ("en", "You stole a compass.", "кража"),
    ("ru", "Iris украла компас.", "кража"),
    ("ja", "あなたは羅針盤を盗んだ。", "кража"),
    ("zh", "你偷走了指南针。", "кража"),
    ("en", "You got into a fight with the guard.", "драка"),
    ("ru", "Ты подралась со стражником.", "драка"),
    ("ja", "あなたは殴り合いを始めた。", "драка"),
    ("zh", "你打了一架。", "драка"),
    ("en", "Iris killed a bandit.", "кровь"),
    ("ru", "Iris напилась вина.", "пьянка"),
])
def test_confirmed_event_only_informs_present_speakers(tmp_path, language, prose, kind):
    with opened(tmp_path, language) as gm:
        gm.gm_create("port", "Bay", "Find a lighthouse", "Iris")
        gm.gm_npc("port", "Bo")
        gm.gm_npc("port", "Jo")
        gm.gm_npc("port", "Stone", who="Golem")
        gm.gm_npc("port", "Al", place="Hill")
        row, = narrate(gm, prose)
        assert row["kind"] == kind and row["about"] == ["Iris"] and not row["public"]
        assert row["hands"] == {"Bo": 0, "Jo": 0} and "Iris" in row["text"]
        assert row["text"] != prose
        assert narrate(gm, prose) == [row]


@pytest.mark.parametrize("prose", [
    "You did not steal the compass.", "You stole nothing.", "You stole a glance at the map.",
    "If you stole a compass, Jo would know.", "You stole a compass?", "Jo stole a compass.",
    "You hear that Jo stole a compass.", "You killed time.", "You cast a spell.",
    "It is quiet.\nChoices: You stole a compass.", "Ты украла компас во сне.",
    "Ты не украла компас.", "Ты чуть не украла компас.", "Ты убила время.",
    "Ты напилась воды.", "Ты ударила по столу.", "Ты осмотрела украшения.",
    "Ты произнесла заклинание.", "你没有偷走指南针。", "你偷走了指南针吗？",
    "あなたは羅針盤を盗んだら、捕まる。", "あなたは盗んだと言われた。",
])
def test_unconfirmed_prose_and_mundane_events_are_ignored(scene, prose):
    assert not narrate(scene, prose)


def test_named_party_not_the_bystander_is_the_partner(scene):
    row, = narrate(scene, "You made a secret deal with Jo in front of Bo.")
    assert row["about"] == ["Iris", "Jo"] and row["heard"] == ["Bo"]
    assert row["kind"] == "сделка"
    assert not json.loads(scene.gm_story("port"))["simulation"]["town_talk"]


def test_witness_threshold_public_location_and_magic(tmp_path):
    with opened(tmp_path) as gm:
        gm.gm_create("port", "Bay", "Find a lighthouse", "Iris")
        gm.gm_npc("port", "Jo")
        assert not narrate(gm, "You stole a compass.")
        gm.start_blueprint("market", {"hero": "Iris", "world": "Market", "title": "Bay", "premise": "Find a pilot.",
                                         "era": "fantasy", "map_free": False})
        row, = narrate(gm, "You cast a spell.", campaign="market")
        assert row["kind"] == "колдовство" and row["public"] and row["heard"] == []
        gm.panel_action("market", gm._read("market")["turn"], "system_toggle", {"name": "magic"})
        assert len(narrate(gm, "You cast a spell.", campaign="market")) == 1


def test_failed_model_retry_undo_and_other_hero_attribution(scene):
    scene.gm_hero("port", "two", "Kai")
    start = scene._read("port")["turn"]
    before = json.loads(scene._resolve_turn("port", "look", start, player_text="I stole a compass.", hero="Kai"))
    assert before["scene_retry"] and not before["simulation"]["rumors"]
    scene.ctx.llm = SimpleNamespace(chat_json=lambda *a, **kw: {"narration": "You stole a compass."})
    done = json.loads(scene.retry_narration("port", start + 1))
    row, = done["simulation"]["rumors"]
    assert row["about"] == ["Kai"] and "Kai" in row["text"]
    assert json.loads(scene.retry_narration("port", start + 1)) == {"error": "stale"}
    scene.rewind("port", start + 1)
    assert not narrate(scene, "Iris stole a compass.", name="Kai")
    scene.panel_action("port", scene._read("port")["turn"], "system_toggle", {"name": "reputation"})
    assert not narrate(scene, "You stole a compass.", name="Kai")


def test_narrated_menu_action_is_recorded_but_an_unrelated_manual_action_is_not(scene):
    rev = scene._read("port")["turn"]
    scene.set_narration("port", rev, True)
    scene.ctx.llm = SimpleNamespace(chat_json=lambda *a, **kw: {"narration": "Iris got into a fight."})
    rev = scene._read("port")["turn"]
    out = json.loads(scene._resolve_turn("port", "look", rev))
    assert out.get("narration") == "Iris got into a fight."
    row, = out["simulation"]["rumors"]
    assert row["kind"] == "драка"
    scene.ctx.llm = SimpleNamespace(chat_json=lambda *a, **kw: {"narration": "Iris stole the keys."})
    out = json.loads(scene._resolve_turn("port", "standing home|+2", out["revision"]))
    assert out["simulation"]["rumors"] == [row]


def test_scene_selection_informs_art_advice_and_long_story_prompt(scene):
    from plugins.gm.keyart import composition

    def step(cmd):
        rev = scene._read("port")["turn"]
        out = json.loads(scene._resolve_turn("port", cmd, rev))
        assert "error" not in out
        return out

    step("company only|Bo")
    step("rumor_circle work|Doors are locked")
    assert json.loads(scene.gm_craft("port"))["cast"] == ["Bo"]
    saved = scene._read("port")
    assert composition(saved) == ["Bay", ["Bo"]]
    saved["bag"] = {f"crate {i}": 1 for i in range(1500)}
    with scene.db.transaction():
        scene.db.execute("UPDATE gm_campaign SET world=?", (json.dumps(saved),))
    prompts = []

    def reply(messages, schema, **kwargs):
        prompts.append(json.loads(messages[-1]["content"]))
        if "verb" in schema["properties"]:
            return {"verb": "look", "argument": "-"}
        return {"narration": "You look at the pier."}

    scene.ctx.llm = SimpleNamespace(chat_json=reply)
    result = json.loads(scene.play("port", "I take a closer look.", saved["turn"]))
    assert result["narration"] == "You look at the pier."
    assert prompts[0]["people"] == ["Bo"] and list(prompts[-1]["cast_now"]) == ["Bo"]
    status = prompts[-1]["simulation"]
    assert status["company"] == ["Bo"] and status["standing"] == {"work": -5}
    assert status["circles"][0]["text"] == "Doors are locked"


@pytest.mark.parametrize("action", ["steal", "fight"])
def test_direct_action_never_makes_a_private_witness_a_public_broadcast(scene, action):
    rev = scene._read("port")["turn"]
    s = json.loads(scene._resolve_turn("port", action, rev))
    row, = s["simulation"]["rumors"]
    assert not row["public"] and row["heard"] == ["Bo", "Jo"]
    assert "Iris" in row["text"]


def test_personality_on_a_card_can_rule_out_a_witness(scene):
    scene.gm_npc("port", "Bo", card="personality: безмолвный наблюдатель")
    assert not narrate(scene, "You got into a fight.")


def test_no_magic_in_disabled_fantasy_even_in_new_scene(tmp_path):
    with opened(tmp_path) as gm:
        gm.gm_create("port", "Temple", "Magic in the city", "Iris", era="fantasy")
        gm.panel_action("port", 0, "system_toggle", {"name": "magic"})
        assert not narrate(gm, "You cast a spell.")
