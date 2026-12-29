"""Read a hero's current leisure activity from the private Telegram sheet."""

import pytest
from test_game_panels import enter
from test_game_panels import panel as panel


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_hobby_on_private_sheet(panel, lang):
    with panel(lang) as ui:
        gm = ui.gm
        gm.gm_create("bay", "Quay", "Find a pilot", "Iris")
        gm.panel_action(
            "bay",
            ui.state()["revision"],
            "edit",
            {"op": "need", "name": "стресс", "value": 80},
        )
        enter(ui)
        hint = ui.tap(ui.t["btn_profile"])
        gm.panel_action(
            "bay",
            ui.state()["revision"],
            "records",
            {"text": "hobby Iris: Chess\nhobby Iris: Paint | 30 min"},
        )
        enter(ui)
        sheet = ui.tap(ui.t["btn_profile"])
        assert "Paint" in sheet and "3/100" in sheet and "Chess" in sheet
        tip = gm.lines["panel"]["hobby_hint"]
        assert tip in hint and tip not in sheet
