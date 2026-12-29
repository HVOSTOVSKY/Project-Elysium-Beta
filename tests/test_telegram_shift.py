"""Exercise the real shift callback path without a Telegram connection."""

import pytest
from test_game_panels import enter
from test_game_panels import panel as panel


@pytest.mark.parametrize("lang", ["ru", "en", "zh", "ja"])
def test_play_from_jobs(panel, lang):
    with panel(lang) as ui:
        gm = ui.gm
        gm.gm_create("bay", "Quay", "Find a pilot", "Iris")
        s = ui.state()
        gm.panel_action(
            "bay",
            s["revision"],
            "records",
            {"text": f"job Iris: Cook | 0-15 | 85 | {s['location']}"},
        )
        labels = gm.lines["finance"]
        enter(ui)
        ui.tap(ui.t["btn_inventory"])
        ui.tap(labels["jobs"])
        ui.tap(labels["play_shift"] + " · Cook")
        for step in range(1, 4):
            s = ui.state()
            assert f"{step}/3" in s["last"]
            cb = ui.buttons()[labels["next_scene" if step < 3 else "finish_shift"]]
            assert ui.t["stale"] in ui.tap(callback=cb, user="73")
            assert ui.state() == s
            ui.tap(callback=cb)
            after = ui.state()
            assert after["revision"] == s["revision"] + 1
            assert ui.t["stale"] in ui.tap(callback=cb)
            assert ui.state() == after
            if step < 3:
                enter(ui)
        assert after["hour"] == 15 and after["coins"] == s["coins"] + 85


def test_shift_on_clock_and_quick_pay(panel):
    with panel("ru") as ui:
        gm = ui.gm
        gm.gm_create("bay", "Quay", "Find a pilot", "Iris")
        s = ui.state()
        gm.panel_action(
            "bay",
            s["revision"],
            "records",
            {"text": f"job Iris: Guide | 6-15 | 85 | {s['location']}"},
        )
        labels = gm.lines["finance"]
        enter(ui)
        ui.tap(ui.t["btn_clock"])
        msg = ui.tap(ui.t["clock_short"])
        assert labels["choose_shift"] in msg
        ui.tap(labels["skip_shift"])
        assert ui.state()["hour"] == 15 and ui.state()["coins"] == s["coins"] + 85
