"""Use the Telegram work board to promote a hero with a single-use callback."""

import pytest
from test_game_panels import enter
from test_game_panels import panel as panel


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_promotion_bound_to_revision_and_player(panel, lang):
    with panel(lang) as ui:
        gm = ui.gm
        gm.gm_create("bay", "Quay", "Find a pilot", "Iris")
        gm.panel_action(
            "bay",
            ui.state()["revision"],
            "records",
            {
                "text": "job Iris: Secretary | 0-24 | 100\n"
                + "career Iris: growth\n" * 4
            },
        )
        labels = gm.lines["finance"]
        enter(ui)
        ui.tap(ui.t["btn_inventory"])
        assert "100/100" in ui.tap(labels["jobs"])
        cb = ui.buttons()[labels["promote"] + " · Secretary"]
        before = ui.state()
        assert ui.t["stale"] in ui.tap(callback=cb, user="73")
        assert ui.state() == before
        ui.tap(callback=cb)
        paid = ui.state()
        assert paid["job"]["pay"] == 125 and paid["career"]["step"] == 1
        assert ui.t["stale"] in ui.tap(callback=cb)
        assert ui.state() == paid
