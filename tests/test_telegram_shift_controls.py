"""Use the clock and the contract board with a simulated Telegram transport."""

import pytest
from test_game_panels import enter
from test_game_panels import panel as panel


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_return_to_dismissed_shift(panel, lang):
    with panel(lang) as ui:
        gm = ui.gm
        gm.gm_create("bay", "Quay", "Find a pilot", "Iris")
        gm.panel_action(
            "bay",
            ui.state()["revision"],
            "records",
            {"text": "job Iris: Cook | 6-15 | 85 | Quay"},
        )
        labels = gm.lines["finance"]
        enter(ui)
        ui.tap(ui.t["btn_clock"])
        ui.tap(ui.t["clock_short"])
        s = ui.state()
        close = ui.buttons()[labels["dismiss_shift"]]
        assert ui.t["stale"] in ui.tap(callback=close, user="73")
        assert ui.state() == s
        ui.tap(callback=close)
        assert not ui.state()["shift_card"]
        assert ui.t["stale"] in ui.tap(callback=close)
        enter(ui)
        ui.tap(ui.t["btn_inventory"])
        ui.tap(labels["jobs"])
        ui.tap(labels["ask_shift"] + " · Cook")
        assert ui.state()["minute"] == s["minute"] and ui.state()["hour"] == s["hour"]
        assert ui.state()["coins"] == s["coins"]
        assert labels["dismiss_shift"] in ui.buttons()
        ui.tap(labels["skip_shift"])
        assert ui.state()["coins"] == s["coins"] + 85 and ui.state()["hour"] == 15
