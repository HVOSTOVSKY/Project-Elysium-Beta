"""Take a route from the scene and wait from the Telegram clock."""

import pytest
from test_game_panels import enter
from test_game_panels import panel as panel


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_event(panel, lang):
    with panel(lang) as ui:
        gm = ui.gm
        gm.ctx.llm = None
        gm.gm_create("bay", "Quay", "Find a pilot", "Iris")
        gm.gm_place("bay", "Quay", ways="Tower @ 10m")
        gm.gm_act("bay", "event today 06:30|Concert|Tower", ui.state()["revision"])
        enter(ui)
        ui.tap(ui.t["btn_sit"])
        s = ui.state()
        cb = ui.buttons()[s["calendar_card"]["варианты"][0]["label"]]
        assert ui.t["stale"] in ui.tap(callback=cb, user="73")
        assert ui.state() == s
        ui.tap(callback=cb)
        assert ui.state()["location"] == "Tower"
        assert ui.t["stale"] in ui.tap(callback=cb)
        enter(ui)
        ui.tap(ui.t["btn_clock"])
        ui.tap(ui.state()["calendar_card"]["варианты"][0]["label"])
        assert ui.state()["minute"] == 30 and not ui.state()["appointments"]
