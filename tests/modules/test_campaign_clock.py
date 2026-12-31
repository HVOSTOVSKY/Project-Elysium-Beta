"""Public turns must advance one shared clock and preserve each hero's needs."""

import json
from types import SimpleNamespace

import pytest

from ely.core.store import Store
from plugins.gm.plugin import GameMaster


@pytest.fixture
def gm(tmp_path):
    game = GameMaster()
    game.setup(
        SimpleNamespace(
            store=Store(tmp_path / "clock.db"), cfg=SimpleNamespace(locale="en")
        )
    )
    game.gm_create("port", "Port", "Find the ferry", "Iris")
    try:
        yield game
    finally:
        game.db.close()


def state(gm):
    return json.loads(gm.gm_state("port"))


def move(gm, action):
    rev = state(gm)["revision"]
    after = json.loads(gm.gm_act("port", action, rev))
    assert after.get("revision") == rev + 1, (action, after.get("error"))
    return after


def clock(s):
    return s["hour"] * 60 + s["minute"]


def test_deadline_passes_once_and_rewind_restores_clock(gm):
    assert clock(move(gm, "deadline 30|Ferry")) == 360
    move(gm, "wait 25m")
    assert clock(move(gm, "look")) == 387
    assert "Ferry" not in move(gm, "look")["last"]
    after = move(gm, "wait 1m")
    assert "Ferry" in after["last"]
    gm.rewind("port", after["revision"])
    assert clock(state(gm)) == 389
    assert "Ferry" in move(gm, "look")["last"]
    assert "Ferry" not in move(gm, "look")["last"]


def test_story_pauses_incidental_time(gm):
    gm.gm_freeplay("port", False)
    assert clock(move(gm, "look")) == 360
    assert clock(move(gm, "wait 20m")) == 380
    assert clock(move(gm, "travel Bay")) == 380
    gm.gm_freeplay("port", True)
    assert clock(move(gm, "travel Inn")) == 383


@pytest.mark.parametrize(
    "message", ["подождать 20 минут", "wait for 20 minutes", "等待20分钟", "20分待つ"]
)
def test_spoken_wait_is_exact_without_model(gm, message):
    after = json.loads(gm.play("port", message, 0))
    assert "error" not in after
    assert clock(after) == 380
    assert after["history"][-1]["elapsed_minutes"] == 20
    assert after["history"][-1]["action"] == message
    assert json.loads(gm.play("port", message, 0))["error"] == "stale"
    assert clock(state(gm)) == 380


def test_sleep_and_alarm_across_midnight(gm):
    move(gm, "wait 23:50")
    gm.panel_action("port", 1, "alarm", {"value": "00:12"})
    after = json.loads(gm.play("port", "спать до утра", 2))
    assert clock(after) == 1452
    assert "alarm" not in after and "00:12" in after["last"]
    assert after["history"][-1]["elapsed_minutes"] == 22
    assert "⏰" not in move(gm, "rest 30m")["last"]


def test_small_turns_accumulate_for_each_hero_and_reset_independently(gm):
    gm.gm_hero("port", "second", "Kit")
    for _ in range(5):
        after = move(gm, "look")
    assert after["needs"]["жажда"] == after["heroes"]["Kit"]["needs"]["жажда"] == 1
    after = json.loads(
        gm.play("port", "wait 50 minutes", after["revision"], hero="Kit")
    )
    assert after["needs"]["жажда"] == after["heroes"]["Kit"]["needs"]["жажда"] == 6
    assert after["needs"]["голод"] == after["heroes"]["Kit"]["needs"]["голод"] == 4
    after = move(gm, "drink")
    assert after["needs"]["жажда"] == 0
    assert after["heroes"]["Kit"]["needs"]["жажда"] >= 6


def test_quoted_wait_and_directives_do_not_advance_time(gm, monkeypatch):
    monkeypatch.setattr(
        "plugins.gm.director.response", lambda *args: {"verb": "look", "argument": "-"}
    )
    monkeypatch.setattr(gm, "gm_narrate", lambda *args: "{}")
    after = json.loads(
        gm.play("port", "Осматриваюсь [поспать 8 часов] и говорю «подожди 30 минут»", 0)
    )
    assert clock(after) == 363
    assert after["history"][-1]["elapsed_minutes"] == 3


def test_desktop_and_miniapp_understand_spoken_wait(gm):
    from modules.communications.local_web.game import GameMixin

    web = GameMixin()
    web.app = SimpleNamespace(
        registry=SimpleNamespace(plugins={"gm": SimpleNamespace(instance=gm)})
    )
    for revision, message in enumerate(
        ("подождать 10 минут", "wait for 10 minutes", "10分待つ", "等待10分钟")
    ):
        result = web.game_say({"party": "port", "text": message, "revision": revision})
        assert clock(result) == 360 + 10 * (revision + 1)
        assert result["history"][-1]["action"] == message


def test_story_drink_resets_thirst_without_ticking(gm):
    gm.gm_freeplay("port", False)
    move(gm, "wait 1")
    after = move(gm, "drink")
    assert after["needs"]["жажда"] == 0
    assert clock(after) == 420


def test_early_morning_jump_keeps_yesterdays_message(gm):
    for action in ("meet Lee|Charts", "talk Lee", "talk Lee", "travel Lake"):
        move(gm, action)
    after = move(gm, "wait 24")
    assert after["inbox"][-1]["в"] == 540
    assert move(gm, "wait 24")["inbox"] == after["inbox"]


def test_nap_changes_only_sleepers_fatigue_and_night_includes_crew(gm):
    gm.gm_hero("port", "second", "Kit")
    move(gm, "wait 6")
    after = move(gm, "rest 1")
    assert after["needs"]["усталость"] == 6
    assert after["heroes"]["Kit"]["needs"]["усталость"] == 21
    move(gm, "wait 23:00")
    after = move(gm, "rest 08:00")
    assert (
        after["needs"]["усталость"] == after["heroes"]["Kit"]["needs"]["усталость"] == 5
    )


def test_paused_needs_and_manual_override_preserve_minutes(gm):
    move(gm, "wait 9m")
    gm.panel_action("port", 1, "system_toggle", {"name": "needs"})
    move(gm, "wait 1")
    gm.panel_action("port", 3, "system_toggle", {"name": "needs"})
    assert move(gm, "wait 1m")["needs"]["жажда"] == 1
    move(gm, "wait 9m")
    gm.panel_action("port", 6, "edit", {"op": "need", "name": "жажда", "value": 10})
    assert move(gm, "wait 1m")["needs"]["жажда"] == 10


def test_invalid_time_and_quoted_requests_never_skip(gm):
    before = state(gm)
    for action in ("wait 24:00", "rest 25:15", "rest 1441m", "rest 0m"):
        assert json.loads(gm.gm_act("port", action, 0))["error"] == "illegal"
    for phrase in ("wait for 25 hours", "0分待つ", "睡到29:01"):
        assert json.loads(gm.play("port", phrase, 0))["error"] == "illegal"
    for phrase in (
        "«подождать 30 минут»",
        "don't wait for 20 minutes",
        "не спать до утра",
    ):
        assert json.loads(gm.play("port", phrase, 0))["error"] == "offline"
    assert state(gm) == before


def test_narrator_keeps_clock_in_large_story(gm, monkeypatch):
    move(gm, "look")
    long_story = json.loads(gm.gm_story("port"))
    long_story["notes"] = ["x" * 15000]
    monkeypatch.setattr(gm, "gm_story", lambda key: json.dumps(long_story))
    captured = {}

    def record(messages, schema, **kwargs):
        captured.update(json.loads(messages[-1]["content"]))
        assert "choices" in schema["properties"]
        return {"narration": "Clear."}

    monkeypatch.setattr(gm.ctx, "llm", SimpleNamespace(chat_json=record), raising=False)
    gm.gm_narrate("port")
    assert captured["simulation"]["minutes"] == 362
    assert captured["elapsed_minutes"] == 2


def test_alarms_belong_to_the_selected_hero_and_follow_shared_time(gm):
    gm.gm_hero("port", "guest", "Kai")
    gm.panel_action("port", 1, "alarm", {"value": "07:00", "hero": "Iris"})
    gm.panel_action("port", 2, "alarm", {"value": "08:00", "hero": "Kai"})
    before = state(gm)
    assert before["alarm"] == "07:00"
    assert json.loads(gm.actor_state("port", "Kai"))["alarm"] == "08:00"
    with pytest.raises(ValueError):
        gm.panel_action("port", 3, "alarm", {"value": "10:00", "hero": "Unknown"})
    result = json.loads(gm._resolve_turn("port", "rest 6", 3, hero="Kai"))
    assert clock(result) == 480
    assert "07:00" in result["last"] and "08:00" in result["last"]
    assert "alarm" not in state(gm)
    assert "alarm" not in json.loads(gm.actor_state("port", "Kai"))
    gm.rewind("port", 4)
    assert state(gm)["alarm"] == "07:00"
    assert json.loads(gm.actor_state("port", "Kai"))["alarm"] == "08:00"


def test_character_habits_use_real_rows_and_run_on_the_right_trigger(gm):
    def edit(**data):
        return gm.panel_action(
            "port", state(gm)["turn"], "edit", {"op": "habit", **data}
        )

    edit(add=1, when="перед сном", what="Закрыть ставни")
    edit(add=1, when="после сна", what="Завтрак")
    edit(add=1, when="после сна", what="Душ")
    edit(add=1, when="при встрече", what="Снять шляпу")
    page = state(gm)
    rows = gm.panel_view(page, page)["edit"]["habits"]
    assert [row["index"] for row in rows] == [0, 1, 2, 3]
    edit(index=rows[1]["index"])
    assert [row["on"] for row in state(gm)["habits"]] == [True, False, True, True]
    assert "Закрыть ставни" not in move(gm, "wait 1")["last"]
    first = move(gm, "rest 7")
    assert "Закрыть ставни" in first["last"] and "Душ" in first["last"]
    assert "Завтрак" not in first["last"] and first["needs"]["гигиена"] == 100
    edit(index=1)
    after = move(gm, "rest 6")
    assert "Завтрак" in after["last"] and after["needs"]["голод"] == 5
    assert "Снять шляпу" in move(gm, "meet Ray|Ferry")["last"]
    edit(index=1, delete=1)
    assert "Завтрак" not in move(gm, "rest 6")["last"]


def test_sleep_without_alarm_is_deterministic_and_reversible(gm):
    move(gm, "wait 01:00")
    woke = move(gm, "rest natural")
    assert 9 * 60 <= clock(woke) % 1440 <= 750
    gm.rewind("port", woke["revision"])
    assert clock(move(gm, "rest natural")) == clock(woke)


def test_habits_follow_home_boundaries_in_other_languages(gm):
    for when, what in (("перед выходом", "Keys"), ("дома", "Tea")):
        gm.panel_action(
            "port",
            state(gm)["turn"],
            "edit",
            {"op": "habit", "add": 1, "when": when, "what": what},
        )
    assert "Tea" in move(gm, "travel Home")["last"]
    inside = move(gm, "travel Home · Hall")["last"]
    assert "Tea" not in inside and "Keys" not in inside
    assert "Keys" in move(gm, "travel Dock")["last"]
    assert "Tea" in move(gm, "travel 自宅")["last"]


def test_habit_duplicate_keeps_player_choice_and_revision(gm):
    def add(text):
        gm.panel_action(
            "port",
            state(gm)["turn"],
            "edit",
            {
                "op": "habit",
                "add": 1,
                "when": "дома",
                "what": text,
            },
        )

    add("Пьёт воду")
    gm.panel_action("port", 1, "edit", {"op": "habit", "index": 0})
    before = state(gm)
    with pytest.raises(ValueError):
        add("  пьет   ВОДУ ")
    assert state(gm) == before
    assert not before["habits"][0]["on"]


def test_habit_capacity_is_per_character_and_recovery_respects_it(gm):
    gm.panel_action("port", 0, "hero_add", {"name": "Kai"})
    for i in range(40):
        gm.panel_action(
            "port",
            i + 1,
            "edit",
            {
                "op": "habit",
                "when": "дома",
                "what": f"Task {i}",
                "add": 1,
            },
        )
    before = state(gm)
    with pytest.raises(ValueError):
        gm.panel_action(
            "port",
            41,
            "edit",
            {
                "op": "habit",
                "when": "дома",
                "what": "Task 41",
                "add": 1,
            },
        )
    assert state(gm) == before
    gm.panel_action(
        "port",
        41,
        "records",
        {"text": "fact: Iris learned a new recipe.\nfact: Kai learned a new recipe."},
    )
    result = gm.panel_action("port", 42, "history_sync", {"step": "habits"})
    assert result["history_sync"]["habits_added"] == 1
    assert state(gm)["habits"] == before["habits"]
    assert not json.loads(gm.actor_state("port", "Kai"))["habits"][0]["on"]
    gm.panel_action("port", 43, "edit", {"op": "habit", "delete": 1, "index": 0})
    assert (
        gm.panel_action("port", 44, "history_sync", {})["history_sync"]["habits_added"]
        == 1
    )
    assert not state(gm)["habits"][-1]["on"]


def test_template_choices_follow_era_and_hero(gm):
    def choices():
        current = state(gm)
        return {
            t["key"]: t["what"]
            for t in gm.panel_view(current, current)["edit"]["habit_templates"]
        }

    def edit(op, **params):
        gm.panel_action("port", state(gm)["revision"], "edit", {"op": op, **params})

    for era in ("modern", "fantasy", "future", "old"):
        edit("era", value=era)
        catalog = choices()
        assert len(catalog) >= 20 and len(set(catalog.values())) == len(catalog)
        assert ("phone" in catalog) == (era in ("modern", "future"))
        assert ("purse" in catalog) == (era in ("old", "fantasy"))
        with pytest.raises(ValueError):
            edit("habit_template", template="purse" if "phone" in catalog else "phone")
    edit("era", value="modern")
    edit("sex", value="мужчина")
    assert {"beard", "shave"} <= choices().keys() and "groom" not in choices()
    edit("racefield", field="кожа", value="soft fur")
    assert "coat" in choices() and not {"beard", "shave"} & choices().keys()
    edit("sex", value="женщина")
    assert "clean" in choices() and "groom" not in choices()


def test_template_switching_locale_never_reactivates_a_disabled_entry(gm):
    gm.panel_action(
        "port", 0, "edit", {"op": "habit_template", "template": "breakfast"}
    )
    gm.panel_action("port", 1, "edit", {"op": "habit", "index": 0})
    gm.lines["routines"]["breakfast"] = "吃早餐"
    current = state(gm)
    data = gm.panel_view(current, current)["edit"]
    assert data["habits"][0]["what"] == "吃早餐"
    assert not data["habits"][0]["on"]
    assert all(t["key"] != "breakfast" for t in data["habit_templates"])
    with pytest.raises(ValueError):
        gm.panel_action(
            "port",
            2,
            "edit",
            {
                "op": "habit",
                "when": "после сна",
                "what": "吃早餐",
                "add": 1,
            },
        )
    gm.panel_action("port", 2, "edit", {"op": "habit_template", "template": "all"})
    after = state(gm)
    assert not after["habits"][0]["on"]
    assert sum(h.get("template") == "breakfast" for h in after["habits"]) == 1
    assert "吃早餐" not in move(gm, "rest 7")["last"]


def test_installed_template_pack_is_atomic_when_not_enough_slots(gm):
    for i in range(23):
        gm.panel_action(
            "port", i, "edit",
            {"op": "habit", "when": "дома", "what": f"Task {i}", "add": 1},
        )
    before = state(gm)
    with pytest.raises(ValueError):
        gm.panel_action("port", 23, "edit", {"op": "habit_template", "template": "all"})
    assert state(gm) == before
    gm.panel_action("port", 23, "edit", {"op": "habit_template", "template": "breakfast"})
    assert state(gm)["habits"][-1]["template"] == "breakfast"


def test_template_translation_keys_and_effects(gm):
    import tomllib
    from pathlib import Path

    from plugins.gm import hero_habits

    voices = tomllib.loads(Path(hero_habits.__file__).with_name("voices.toml").read_text("utf-8"))
    keys = [key for group in hero_habits.TEMPLATES for key in group]
    assert len(keys) == len(set(keys)) == 42
    assert len(hero_habits.TEMPLATES) == len(hero_habits.TIMES)
    for locale in ("en", "ru", "ja", "zh"):
        pack = voices[locale]["routines"]
        assert set(pack) == set(keys)
        assert all(v.strip() and len(v) <= 240 for v in pack.values())
        assert len(set(pack.values())) == len(keys)

    for index, key in enumerate(("water", "breakfast", "shower")):
        gm.panel_action("port", index, "edit", {"op": "habit_template", "template": key})
    gm.lines["routines"] = voices["ja"]["routines"]
    after = move(gm, "rest 7")
    for key in ("water", "breakfast", "shower"):
        assert gm.lines["routines"][key] in after["last"]
    assert after["needs"]["жажда"] == 0 and after["needs"]["голод"] == 5


@pytest.mark.parametrize("wash,drink,eat", [
    ("Принимаю душ.", "Я пью воду.", "Съедаю паёк."),
    ("I take a shower.", "I drink water.", "I eat a ration."),
    ("シャワーを浴びる。", "水を飲みます。", "保存食を食べる。"),
    ("我洗澡。", "我喝水。", "我吃一份口粮。"),
])
def test_spoken_care_and_supplies_run_without_a_classifier(gm, wash, drink, eat):
    from modules.communications.local_web.game import GameMixin

    web = GameMixin()
    web.app = SimpleNamespace(
        registry=SimpleNamespace(plugins={"gm": SimpleNamespace(instance=gm)})
    )
    gm.gm_hero("port", "second", "Kit")
    move(gm, "wait 3")
    gm.panel_action("port", 2, "edit", {"op": "makeup", "look": "вечерний", "hero": "Kit"})
    assert json.loads(gm.play("port", eat, 3, hero="Kit"))["error"] == "illegal"
    assert state(gm)["revision"] == 3
    gm.gm_thing("port", "ration", who="Kit")
    before = state(gm)
    expected = clock(before)
    for rev, (message, verb, minutes, field, target) in enumerate((
        (wash, "wash", 15, "гигиена", 100),
        (drink, "drink", 6, "жажда", 0),
        (eat, "eat", 25, "голод", 0),
    ), 4):
        result = web.game_say({"party": "port", "hero": "Kit", "revision": rev, "text": message})
        expected += minutes
        assert clock(result) == expected
        assert result["history"][-1]["resolved"] == verb
        assert result["heroes"]["Kit"]["needs"][field] == target
        assert result["bag"] == before["bag"] and not result["heroes"]["Kit"].get("cosmetics")
    amount = before["heroes"]["Kit"]["bag"]["ration"]
    assert state(gm)["heroes"]["Kit"]["bag"].get("ration", 0) == amount - 1
    assert json.loads(gm.play("port", eat, 6, hero="Kit")) == {"error": "stale"}
    gm.rewind("port", 7)
    assert state(gm)["heroes"]["Kit"]["bag"]["ration"] == amount


def test_story_wash_removes_only_unlocked_makeup_and_preserves_the_clock(gm):
    gm.gm_freeplay("port", False)
    gm.panel_action("port", 1, "edit", {"op": "makeup", "look": "вечерний"})
    gm.panel_action("port", 2, "edit", {"op": "makeup", "slot": "веки", "perm": 1})
    result = move(gm, "wash")
    assert result["cosmetics"] == {"веки": "графит"}
    assert clock(result) == 360
    gm.rewind("port", 4)
    assert "губы" in state(gm)["cosmetics"]


def test_care_is_an_explicit_choice(gm):
    for phrase in ("Пью воду?", "Я не принимаю душ", "Скажи: пью воду", "Я ем суп",
                   "I eat dinner.", "Do I drink water?", "I wash the dishes.",
                   "水を飲まない。", "我不喝水。", "我吃一份口粮吗？", "I drink tea."):
        assert not gm.local_command(state(gm), phrase)
    gm.panel_action("port", 0, "system_toggle", {"name": "needs"})
    for phrase in ("I take a shower.", "Пью воду."):
        assert json.loads(gm.play("port", phrase, 1))["error"] == "illegal"
        assert state(gm)["revision"] == 1


@pytest.mark.parametrize(
    "message",
    [
        "подождать 1 час 30 минут",
        "поспать 1 ч. 30 мин.",
        "подожду 1 час и 30 минут",
        "wait for 1 hour and 30 minutes",
        "sleep for 1h30m",
        "等待1小时30分钟",
        "睡1小时30分钟",
        "1時間30分待つ",
        "1時間30分寝る",
    ],
)
def test_combined_duration_crosses_midnight_once_offline(gm, message):
    move(gm, "deposit 10")
    before = move(gm, "wait 23:45")
    after = json.loads(gm.play("port", message, before["revision"]))
    assert "error" not in after
    assert after["history"][-1]["elapsed_minutes"] == 90
    assert clock(after) == 24 * 60 + 75
    assert after["simulation"]["account"] == 11
    assert after["payments"][-1]["time"] == 1440
    gm.rewind("port", after["revision"])
    restored = state(gm)
    assert restored["payments"] == before["payments"]
    assert clock(restored) == clock(before)


def test_combined_wait_rechecks_limits_and_only_matches_whole_requests(gm):
    from plugins.gm import pace

    before = state(gm)
    assert pace.spoken("поспать на 1 час 30 минут") == "rest 90m"
    assert pace.spoken("wait 1h 30m") == "wait 90m"
    assert pace.spoken("1時間30分待つ") == "wait 90m"
    assert pace.spoken("睡1小时30分钟") == "rest 90m"
    for text in ("wait 24h 1m", "посплю 0 ч 0 мин", "等待30小时10分钟", "25時間15分待つ"):
        assert json.loads(gm.play("port", text, 0))["error"] == "illegal"
    for text in (
        "«подождать 1 час 20 минут»", "не спать 1 ч 30 мин", "1時間30分待つと思った",
        "wait 1h 30m then leave", "睡1小时30分钟吗", "wait 1h and", "sleep 1h -30m",
    ):
        assert pace.spoken(text) is None
    assert state(gm) == before
