"""Shared traditions in a campaign, distinct from each character's relatives."""

import json

import pytest
from test_campaign_employment import act, legacy, opened, restore, view
from test_campaign_payers import records
from test_campaign_scene_inventory import scene

from tools.import_campaign import transfer


@pytest.mark.parametrize(
    "lang,key,score,ritual,tea,care,fight",
    [
        (
            "ru",
            "Дом",
            "тепло",
            "ритуал",
            "вечерний чай",
            "Ты обнимаешь Ada и готовишь завтрак.",
            "Ты хлопнула дверью.",
        ),
        (
            "en",
            "Household",
            "warmth",
            "tradition",
            "evening tea",
            "You cooked breakfast together.",
            "You slammed the door.",
        ),
        (
            "ja",
            "家庭",
            "温かさ",
            "習慣",
            "夕方のお茶",
            "一緒に朝ごはんを作った。",
            "ドアを強く閉めた。",
        ),
        ("zh", "家庭", "温暖", "传统", "晚间喝茶", "你们一起做早餐。", "你摔门而去。"),
    ],
)
def test_shared_home_requires_family_or_an_explicit_record(
    tmp_path, lang, key, score, ritual, tea, care, fight
):
    restore(tmp_path, [])
    with opened(tmp_path, lang) as gm:
        gm.gm_mode("bay", "narrated")
        scene(gm, care)
        assert not view(gm).get("household_line")
        records(gm, f"{key}: {ritual} | {tea}\n{key}: {score} +5 | picnic")
        assert tea in view(gm, "Kai")["household_line"]
        assert view(gm)["household"]["warmth"] == 45
        with pytest.raises(ValueError):
            records(gm, f"{key}: {ritual} | {tea.upper()}")
        scene(gm, care)
        assert view(gm)["household"]["warmth"] == 47
        scene(gm, "«" + fight + "»")
        assert view(gm)["household"]["warmth"] == 47
        scene(gm, fight)
        assert view(gm)["household"]["warmth"] == 44
        assert view(gm)["household"]["events"] == 2
        records(gm, f"{key}: {ritual} - {tea}")
        assert tea not in view(gm)["household_line"]
        gm.rewind("bay", view(gm)["revision"])
    with opened(tmp_path, lang) as gm:
        assert tea in view(gm)["household_line"]
        assert (
            tea in json.loads(gm.gm_story("bay"))["simulation"]["household"]["rituals"]
        )


def test_day_boundaries_milestone_and_purse_isolation(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        for delta, expected in [(5, 45), (8, 48), (-3, 45), (-36, 32), (80, 48)]:
            records(gm, f"Дом: тепло {delta:+d}")
            assert view(gm)["household"]["warmth"] == expected
        before = gm._read("bay")
        with pytest.raises(ValueError):
            records(gm, "Дом: тепло +1")
        assert gm._read("bay") == before
        act(gm, "wait 24")
        records(gm, "Дом: тепло +1\nДом: тепло +1")
        assert view(gm)["household"]["events"] == 5
        assert gm.lines["household"]["milestones"][0] in view(gm)["household_line"]
        records(gm, "Дом: сброс")
        assert "household_line" not in view(gm)


def test_ritual_windows_and_sleep(tmp_path):
    restore(tmp_path, [], minute=16 * 60 + 50)
    with opened(tmp_path) as gm:
        records(gm, "Дом: ритуал | Вечерний чай\nДом: ритуал | Завтрак в саду")
        assert "Вечерний чай" not in act(gm, "wait 9m")["last"]
        evening = act(gm, "wait 1m", "Kai")
        assert (
            "Вечерний чай" in evening["last"]
            and "Завтрак в саду" not in evening["last"]
        )
        assert "Вечерний чай" not in act(gm, "wait 59m")["last"]
        assert "Вечерний чай" in act(gm, "wait 1m")["last"]
        records(gm, "Дом: ритуал | Кубики")
        assert "Кубики" not in act(gm, "rest")["last"]


@pytest.mark.parametrize("include", [False, True])
def test_import_keeps_household_but_never_raw_history(tmp_path, include):
    data = {
        "тепло": 57,
        "день": 1,
        "за день": 7,
        "события": 8,
        "ритуалы": ["Вечерний чай"],
        "история": ["Private"],
        "касса": 29,
        "ритуал_напомнена": {"минута": 715},
    }
    src = legacy(tmp_path, [], world={"дом": data})
    transfer(src, tmp_path / "game.db", "p", "bay", with_family=include, apply=True)
    with opened(tmp_path) as gm:
        assert "Private" not in str(gm._read("bay"))
        assert bool(view(gm).get("household")) == include
        assert ("Вечерний чай" in view(gm)["household_line"]) == include
        if not include:
            assert "40/100" in view(gm)["household_line"]
        if include:
            records(gm, "Дом: тепло +5")
            assert view(gm)["household"]["warmth"] == 58
            records(gm, "Дом: сброс")
        assert view(gm)["family_cash"] == 29


def test_shared_and_personal_limits_are_independent(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        gm.gm_npc("bay", "Ada", place="Dock")
        records(gm, "Family Kai: Ada | mother")
        gm.gm_mode("bay", "narrated")
        for _ in range(5):
            scene(gm, "You hugged Ada.")
        assert view(gm, "Kai")["kinship"]["Ada"]["warmth"] == 52
        assert view(gm)["household"]["warmth"] == 48


@pytest.mark.parametrize(
    "home",
    [
        {"ритуалы": ["Tea", "TEA"]},
        {"ритуалы": ["Tea"] * 13},
        {"ритуалы": [33]},
        {"за день": -9},
        {"тепло": False},
        {"день": 30},
        {"заведён": "да"},
        {"ритуал_напомнена": {"минута": 721}},
    ],
)
def test_bad_household_import_leaves_no_new_database(tmp_path, home):
    src = legacy(tmp_path, [], world={"дом": home})
    db = tmp_path / "game.db"
    with pytest.raises(ValueError):
        transfer(src, db, "p", "bay", with_family=True, apply=True)
    assert not db.exists()


def test_household_ledger_records_and_narration(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        gm.panel_action(
            "bay",
            view(gm)["revision"],
            "records",
            {"hero": "Kai", "text": "Дом: касса +35 | Помощь"},
        )
        assert view(gm)["family_cash"] == 35
        assert view(gm)["family_transfers"][-1]["hero"] == "Kai"
        assert view(gm, "Kai")["coins"] == 10
        saved = gm._read("bay")
        with pytest.raises(ValueError):
            records(gm, "Дом: касса -36")
        with pytest.raises(ValueError):
            records(gm, "Дом: касса -+4")
        assert gm._read("bay") == saved
        records(gm, "Дом: касса −5")
        gm.gm_mode("bay", "narrated")
        scene(gm, "У лавки новый ассортимент. Не ссорься! You almost hugged Ada.")
        assert "40/100" in view(gm)["household_line"]
        assert view(gm)["family_cash"] == 30


def test_tradition_editor_limits_and_manual_adjustments(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:

        def save(op, value, kind=""):
            return gm.panel_action(
                "bay",
                view(gm)["revision"],
                "edit",
                {"op": op, "value": value, "kind": kind},
            )

        for i in range(13):
            save("tradition", "Tea " + str(i), "add")
        assert view(gm)["household"]["rituals"] == [
            "Tea " + str(i) for i in range(1, 13)
        ]
        with pytest.raises(ValueError):
            save("tradition", "Tea 0", "remove")
        records(gm, "Household: warmth +8")
        save("home_warmth", "warm")
        save("tradition", "Tea 2", "remove")
        data = view(gm, "Kai")["household"]
        assert data["warmth"] == 58 and data["change"] == 8 and data["events"] == 1
        assert "Tea 2" not in data["rituals"]
        save("home_warmth", "cold")
        assert view(gm)["household"]["warmth"] == 48
