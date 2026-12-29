"""Exercise companion care with multiple active sheets and the shared clock."""

import json

import pytest
from test_campaign_broadcast import start
from test_campaign_employment import act, legacy, opened, view
from test_campaign_payers import records

from tools.import_campaign import transfer


def pet(gm, who="Kai"):
    return view(gm, who)["pet"]


@pytest.mark.parametrize(
    "lang,entry,kind,nick",
    [
        ("en", "Pet Kai: cat Soot | clever", "cat", "Soot"),
        ("ru", "Питомец Kai: кошка Муся | умная", "кошка", "Муся"),
        ("ja", "ペット Kai: 猫 スミ | 賢い", "猫", "スミ"),
        ("zh", "宠物 Kai: 猫 墨墨 | 聪明", "猫", "墨墨"),
    ],
)
def test_companion_clock_is_shared_but_each_sheet_is_personal(
    tmp_path, lang, entry, kind, nick
):
    with opened(tmp_path, lang) as gm:
        start(gm, world="Home")
        records(gm, entry)
        assert "pet" not in view(gm)
        assert pet(gm)["name"] == nick and pet(gm)["kind"] == kind
        assert pet(gm)["hunger"] == 20 and pet(gm)["bond"] == 60
        act(gm, "wait 15m", "Kai")
        act(gm, "wait 45m")
        assert pet(gm)["hunger"] == 23
        records(gm, entry.split(":")[0] + ": " + nick + " | calm")
        assert pet(gm)["hunger"] == 23 and pet(gm)["temper"] == "calm"
        old = gm._read("bay")
        with pytest.raises(ValueError):
            records(gm, entry + "\nPet Unknown: cat Snow")
        assert gm._read("bay") == old
    with opened(tmp_path, lang) as gm:
        assert pet(gm)["hunger"] == 23
        records(gm, entry.split(":")[0] + ": -")
        assert "pet" not in view(gm, "Kai")
        gm.rewind("bay", view(gm)["revision"])
        assert pet(gm)["name"] == nick


def test_hunger_warns_once_daily_at_home_and_ticks_without_rounding_loss(tmp_path):
    with opened(tmp_path) as gm:
        start(gm, world="Home")
        records(gm, "Pet Kai: dog Scout")
        alert = act(gm, "wait 20")
        assert (
            pet(gm)["hunger"] == 80
            and "Scout" in alert["last"]
            and "Kai" in alert["last"]
        )
        assert "Scout" not in act(gm, "wait 1")["last"]
        act(gm, "wait 22")
        assert pet(gm)["bond"] == 60
        after = act(gm, "wait 1")
        assert pet(gm)["bond"] == 57 and pet(gm)["hunger"] == 100
        gm.rewind("bay", after["revision"])
        assert pet(gm)["bond"] == 60


def test_away_from_home(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        records(gm, "Pet Iris: rabbit Clover")
        assert "Clover" not in act(gm, "wait 24")["last"]
        assert pet(gm, "Iris")["hunger"] == 92
        assert "pet" not in json.loads(gm.gm_story("bay"))


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_controls_state_and_narrator_only_show_current_pet(tmp_path, lang):
    with opened(tmp_path, lang) as gm:
        start(gm, world="Home")
        records(gm, "Pet Iris: rabbit Clover\nPet Kai: dog Scout | stubborn")
        gm.gm_mode("bay", "narrated")
        before = view(gm, "Kai")
        labels = gm.lines["companion"]
        panel = gm.panel_view(before, before)
        assert any(
            "Scout" in line and "stubborn" in line and "20/100" in line
            for line in panel["hero_details"]["state"]
        )
        buttons = {m["text"]: m["label"] for m in panel["quick_moves"]}
        assert buttons["pet feed"] == labels["feed"] + " · Scout"
        assert buttons["pet play"] == labels["play"] + " · Scout"
        paid = act(gm, "pet feed", "Kai")
        assert labels["fed"] in paid["last"] and "Scout" in paid["last"]
        assert paid["simulation"]["minutes"] == before["simulation"]["minutes"]
        assert pet(gm)["hunger"] == 0 and pet(gm)["bond"] == 62
        assert pet(gm, "Iris")["hunger"] == 20
        assert not paid.get("scene_retry")
        act(gm, "pet feed", "Kai")
        assert pet(gm)["bond"] == 62
        act(gm, "pet play", "Kai")
        assert pet(gm)["bond"] == 65
        scene = json.loads(gm.gm_story("bay"))
        assert scene["pet"] == {
            "name": "Scout",
            "kind": "dog",
            "hunger": 0,
            "bond": 65,
            "temper": "stubborn",
        }
        assert "pet" not in scene["heroes"]["Iris"]
        act(gm, "pet feed Iris", "Kai", reject=True)
        act(gm, "pet remove", "Kai", reject=True)


def test_no_remote_menu_or_arbitrary_recipient(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        records(gm, "Pet Kai: dog Scout")
        assert "pet" not in view(gm, "Kai")["actions"]
        assert "pet" not in json.loads(gm.gm_story("bay"))["heroes"]["Kai"]
        act(gm, "pet feed", "Kai", reject=True)


@pytest.mark.parametrize(
    "lang,animal,feed,play,scene_text",
    [
        (
            "en",
            "cat Scout",
            "I feed my cat.",
            "I play with Scout.",
            "You fed Scout. You petted Scout.",
        ),
        (
            "ru",
            "кошка Муся",
            "Кормлю кошку.",
            "Играю с Мусей.",
            "Ты покормила Мусю. Ты гладишь Мусю.",
        ),
        (
            "ja",
            "猫 スミ",
            "猫に餌をやる。",
            "スミと遊ぶ。",
            "あなたはスミに餌をあげた。あなたはスミを撫でた。",
        ),
        ("zh", "猫 墨墨", "喂猫。", "和墨墨玩。", "你喂了墨墨。你摸了摸墨墨。"),
    ],
)
def test_spoken_care_and_confirmed_scene_apply_once(
    tmp_path, lang, animal, feed, play, scene_text
):
    from test_campaign_scene_inventory import scene

    with opened(tmp_path, lang) as gm:
        start(gm, world="Home")
        records(gm, "Pet Kai: " + animal)
        gm.gm_mode("bay", "narrated")
        for command, expected in [(feed, 62), (play, 65)]:
            reply = json.loads(
                gm.play("bay", command, view(gm)["revision"], hero="Kai")
            )
            assert "error" not in reply and not reply.get("scene_retry")
            assert pet(gm)["bond"] == expected and not pet(gm)["hunger"]
        act(gm, "wait 2")
        assert pet(gm)["hunger"] == 6
        reply = scene(gm, scene_text + " " + scene_text)
        assert pet(gm)["bond"] == 70 and not pet(gm)["hunger"]
        assert reply["narration"].count(gm.lines["companion"]["fed"]) == 1
        assert reply["narration"].count(gm.lines["companion"]["played"]) == 1
        gm.rewind("bay", view(gm)["revision"])
        assert pet(gm)["hunger"] == 6 and pet(gm)["bond"] == 65


def test_unconfirmed_or_other_actor_cannot_care_for_pet(tmp_path):
    from test_campaign_scene_inventory import scene

    with opened(tmp_path) as gm:
        start(gm, world="Home")
        records(gm, "Pet Kai: dog Scout\nPet Iris: cat Mo")
        gm.gm_mode("bay", "narrated")
        for text in [
            "You fed the cat.",
            "You fed Scout?",
            "You did not feed Scout.",
            "“You fed Scout.”",
            "Iris fed Scout.",
            "You fed Scout II.",
            "If you fed Scout, he would be happy.",
            "Options: You fed Scout.",
        ]:
            scene(gm, text)
        assert pet(gm)["bond"] == 60 and pet(gm, "Iris")["bond"] == 60
        scene(gm, "Kai fed Scout.")
        assert pet(gm)["bond"] == 62


def test_old_companions_restore_only_public_fields_and_preserve_remainders(tmp_path):
    animal = {
        "вид": "кошка",
        "кто": "Муся",
        "нрав": "Упрямая",
        "голод": 79,
        "дробь": 57,
        "привязанность": 81,
        "кормили": 121,
        "считали": 720,
        "unused": "private",
    }
    src = legacy(
        tmp_path,
        [],
        place="Дом",
        world={
            "питомец": {"Kai": animal, "Iris": {"unused": "private"}, "Extra": animal}
        },
    )
    dest = tmp_path / "game.db"
    preview = transfer(src, dest, "p", "bay")
    assert not dest.exists() and preview["pets"] == 1 and "Муся" not in str(preview)
    assert preview | {"applied": True} == transfer(src, dest, "p", "bay", apply=True)
    with opened(tmp_path) as gm:
        assert pet(gm)["temper"] == "Упрямая" and pet(gm)["fed"] == 121
        assert "private" not in json.dumps(gm._read("bay"))
        assert "pet" not in view(gm)
        assert "Муся" in act(gm, "wait 1m")["last"]
        assert pet(gm)["hunger"] == 80
        act(gm, "wait 24")
        assert pet(gm)["bond"] == 78
        assert pet(gm)["hungry_minutes"] == 0


@pytest.mark.parametrize(
    "bad",
    [
        {"голод": 101},
        {"привязанность": True},
        {"дробь": 60},
        {"вид": "unknown"},
        {"голодные_минуты": 1440},
        {"нрав": ["BAD"]},
        {"кто": ""},
    ],
)
def test_old_companions_reject_invalid_numbers_and_names(tmp_path, bad):
    animal = {"вид": "кошка", "кто": "Муся"} | bad
    src = legacy(tmp_path, [], world={"питомец": {"Iris": animal}})
    dest = tmp_path / "game.db"
    with pytest.raises(ValueError):
        transfer(src, dest, "p", "bay", apply=True)
    assert not dest.exists()


def test_arrival_routine_feeds_only_the_returning_hero_pet(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        gm.gm_place("bay", "Home")
        records(gm, "Pet Iris: cat Soot\nPet Kai: rabbit Clover")
        gm.panel_action(
            "bay",
            view(gm)["revision"],
            "edit",
            {"op": "habit_template", "template": "pets"},
        )
        act(gm, "travel Home")
        assert pet(gm, "Iris")["hunger"] == 0 and pet(gm, "Iris")["bond"] == 62
        assert pet(gm)["hunger"] >= 20
        act(gm, "wait 1")
        assert pet(gm, "Iris")["hunger"] == 3


def test_manual_clock_adjustment_does_not_charge_the_same_interval_twice(tmp_path):
    with opened(tmp_path) as gm:
        start(gm, world="Home")
        records(gm, "Pet Kai: cat Pepper")
        before = view(gm)["simulation"]["minutes"]
        assert before < 22 * 60
        stamp = f"02.03.2026, {before // 60 + 1:02}:{before % 60:02}"
        gm.panel_action(
            "bay", view(gm)["revision"], "edit", {"op": "time", "value": stamp}
        )
        assert pet(gm)["hunger"] == 23
        gm.panel_action("bay", view(gm)["revision"], "edit", {"op": "time", "back": 60})
        act(gm, "wait 1")
        assert pet(gm)["hunger"] == 23
        act(gm, "wait 1")
        assert pet(gm)["hunger"] == 26


def test_clock_segments_produce_same_state_as_one_long_interval(tmp_path):
    from copy import deepcopy

    from plugins.gm import pets
    from plugins.gm.campaigns import Party

    with opened(tmp_path) as gm:
        start(gm, world="Home")
        records(gm, "Pet Iris: cat Pepper")
        first = gm._read("bay")
        second = deepcopy(first)
        for state, step in [(first, 15), (second, 2880)]:
            party = Party(state)
            for minute in range(0, 2880, step):
                state["hour"], state["minute"] = divmod(minute + step, 60)
                pets.tick(party, minute, gm.lines["companion"])
        assert first["pet"] == second["pet"]
        assert first["pet"]["bond"] == 57 and first["pet"]["hungry_minutes"] == 240


def test_compact_story_retains_active_pet_and_hides_clock_bookkeeping(
    tmp_path, monkeypatch
):
    from types import SimpleNamespace

    with opened(tmp_path) as gm:
        start(gm, world="Home")
        records(gm, "Pet Iris: cat Clover | calm\nPet Kai: fox Ember")
        act(gm, "wait 1")
        story = json.loads(gm.gm_story("bay"))
        story["notes"] = ["x" * 15000]
        captured = {}

        def record(messages, schema, **kw):
            captured.update(json.loads(messages[-1]["content"]))
            return {"narration": "The bowl rattles."}

        monkeypatch.setattr(
            gm.ctx, "llm", SimpleNamespace(chat_json=record), raising=False
        )
        monkeypatch.setattr(gm, "gm_story", lambda _: json.dumps(story))
        gm.gm_narrate("bay")
        assert captured["pet"] == {
            "name": "Clover",
            "kind": "cat",
            "hunger": 23,
            "bond": 60,
            "temper": "calm",
        }


def test_named_care_outside_home_requires_explicit_spoken_target(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        records(gm, "Pet Kai: dog Scout")
        assert not gm.local_command(view(gm, "Kai"), "I feed the dog.")
        reply = json.loads(
            gm.play("bay", "I feed Scout.", view(gm)["revision"], hero="Kai")
        )
        assert "error" not in reply
        assert pet(gm)["hunger"] == 0 and pet(gm)["bond"] == 62
        act(gm, "pet feed", "Kai", reject=True)
