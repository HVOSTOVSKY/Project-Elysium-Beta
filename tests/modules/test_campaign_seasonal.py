"""Check clothing and weather through actual party turns and saved sheets."""

import json

import pytest
from test_campaign_employment import act, opened, restore, view


@pytest.mark.parametrize(
    "locale,street,coat",
    [
        ("en", "Market Street", "Winter coat"),
        ("ru", "Улица", "Меховая шуба"),
        ("ja", "大通り", "ダウンジャケット"),
        ("zh", "街道", "羽绒服"),
    ],
)
def test_heat_follows_the_wearer(tmp_path, locale, street, coat):
    restore(tmp_path, [], place=street)
    with opened(tmp_path, locale) as gm:
        act(gm, "date 2026-07-01")
        gm.gm_item("bay", coat, "Iris", slot="body")
        before = view(gm)
        assert before["gear"]["body"] == coat
        assert before["simulation"]["season"] == "лето"
        after = act(gm, "wait 1m")
        assert after["needs"]["жажда"] == 3
        assert after["needs"]["усталость"] == 3
        assert view(gm, "Kai")["needs"]["жажда"] == 0
        assert coat in after["last"] and coat in after["wear_status"][-1]
        assert (
            json.loads(gm.gm_story("bay"))["simulation"]["outfit_weather"]
            == after["wear_status"][-1]
        )
        assert (
            gm.wardrobe_view(after)["worn"][0]["warning"] == gm.lines["wardrobe"]["hot"]
        )
    with opened(tmp_path, locale) as gm:
        second = act(gm, "wait 1m")
        assert coat not in second["last"]
        assert second["needs"]["жажда"] == 3
        gm.rewind("bay", second["revision"])
        gm.rewind("bay", view(gm)["revision"])
        assert act(gm, "wait 1m")["needs"]["жажда"] == 3


def toggle(gm, key):
    gm.panel_action("bay", view(gm)["revision"], "system_toggle", {"name": key})


def season(gm, code):
    gm.panel_action("bay", view(gm)["revision"], "season_set", {"value": code})


def test_legacy_override_and_actor_cooldown_cross_the_import_boundary(tmp_path):
    restore(
        tmp_path,
        [],
        place="Beach",
        world={
            "сезон_вручную": "лето",
            "сезон_нота": {"Iris": 720, "Visitor": 99},
            "системы_выкл": ["seasons"],
        },
    )
    with opened(tmp_path) as gm:
        act(gm, "date 2026-01-01")
        for who in ("Iris", "Kai"):
            gm.gm_item("bay", "Fur jacket " + who, who, slot="outer")
        assert view(gm)["simulation"]["season"] == "лето"
        assert view(gm)["disabled"] == ["seasons"]
        assert view(gm)["ledger"]["сезон_нота"] == {"Iris": 720}
        assert "Fur jacket" not in act(gm, "wait 1m")["last"]
        assert "Fur jacket" in act(gm, "wait 1m", "Kai")["last"]
        assert "Fur jacket" not in act(gm, "wait 237m")["last"]
        assert "Fur jacket" in act(gm, "wait 1m")["last"]
        assert view(gm)["ledger"]["сезон_нота"] == {"Iris": 960, "Kai": 722}
        season(gm, "calendar")
        assert view(gm)["simulation"]["season"] == "зима"


def test_crossing_season_and_manual_override_are_reversible(tmp_path):
    restore(tmp_path, [], place="Home", minute=1439)
    with opened(tmp_path) as gm:
        act(gm, "date 2026-05-31")
        before = view(gm)
        june = act(gm, "wait 2m")
        msg = gm.lines["seasonal"]["changed"].format(season="Summer")
        assert msg in june["last"] and june["simulation"]["season"] == "лето"
        assert msg not in act(gm, "wait 2m")["last"]
        season(gm, "winter")
        current = view(gm)
        assert gm.panel_view(current, current)["season_control"]["current"] == "Winter"
        assert current["simulation"]["date"] == june["simulation"]["date"]
        assert "outfit_weather" not in current["simulation"]
        assert act(gm, "wait 1m")["needs"]["стресс"] == 0
        for revision, value in [
            (before["revision"], "summer"),
            (view(gm)["revision"], "x"),
        ]:
            with pytest.raises(ValueError):
                gm.panel_action("bay", revision, "season_set", {"value": value})
        assert view(gm)["simulation"]["season"] == "зима"
        season(gm, "calendar")
        assert view(gm)["simulation"]["season"] == "лето"
        gm.rewind("bay", view(gm)["revision"])
        assert view(gm)["simulation"]["season"] == "зима"


def test_turn_costs_respect_both_switches_and_do_not_stack(tmp_path, monkeypatch):
    from plugins.gm import weather

    restore(tmp_path, [], place="Street")
    monkeypatch.setattr(weather, "weather_of", lambda *_: "метель")
    with opened(tmp_path) as gm:
        act(gm, "date 2026-01-01")
        cold = act(gm, "wait 1m")
        assert cold["needs"]["стресс"] == 2
        assert "No outerwear" in cold["last"]
        assert "No outerwear" not in act(gm, "wait 1m")["last"]
        toggle(gm, "seasonal")
        assert "outfit_weather" not in view(gm)["simulation"]
        assert "The cold" in act(gm, "wait 1m", "Kai")["last"]
        assert "The cold" not in act(gm, "wait 1m", "Kai")["last"]
        toggle(gm, "seasons")
        assert "No outerwear" not in act(gm, "wait 1m")["last"]
        toggle(gm, "needs")
        toggle(gm, "seasonal")
        now = view(gm, "Kai")["needs"]
        assert act(gm, "wait 1m", "Kai")["needs"] == now


@pytest.mark.parametrize(
    "site", ["Home", "Тюремная камера", "病院", "室内", "Underground station"]
)
def test_no_outdoor_costs_in_shelter(tmp_path, site):
    restore(tmp_path, [], place=site)
    with opened(tmp_path) as gm:
        act(gm, "date 2026-01-01")
        row = act(gm, "wait 1m")
        assert "outfit_weather" not in row["simulation"]
        assert row["needs"]["стресс"] == 0


def test_report_explains_sky_and_changes_once_and_preserves_light_layers_in_winter(
    tmp_path,
):
    restore(tmp_path, [], place="Home")
    with opened(tmp_path) as gm:
        gm.gm_item("bay", "Winter jacket", "Iris", slot="outer")
        season(gm, "summer")
        first = view(gm)
        sky = first["simulation"]["weather"]
        card = gm.wardrobe_view(first)["weather"]
        assert len(card["actions"]) == 1
        assert card["actions"][0]["op"] == "weather_remove"
        assert gm.lines["panel"]["weather"][sky] in card["summary"]
        assert view(gm) == first
        season(gm, "winter")
        gm.gm_item("bay", "Summer sandals", "Iris", slot="feet")
        before = view(gm)
        assert not gm.wardrobe_view(before)["weather"]["actions"]
        with pytest.raises(ValueError):
            gm.panel_action(
                "bay",
                before["revision"],
                "wardrobe",
                {"op": "weather_remove", "hero": "Iris"},
            )
        assert before == view(gm)
