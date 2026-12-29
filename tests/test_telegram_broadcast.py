"""Broadcast controls use the current hero, profile language and one-time decisions."""

from contextlib import closing

import pytest
from test_game_panels import enter
from test_game_panels import panel as panel
from test_workstation_port import prepare

from ely.app import App
from ely.i18n import pack


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_broadcast_callbacks(panel, lang):
    with panel(lang) as ui:
        gm, t = ui.gm, ui.t
        gm.gm_create("bay", "Pier", "Find a pilot", "Iris", era="modern")
        enter(ui)
        book = ui.state()["broadcast"]
        assert pack(lang)["mini"]["moves"]["broadcast"] == book["title"]
        assert book["summary"] in ui.tap(book["title"])
        ui.tap(book["gear"])
        assert book["offers"]["mods"]["label"] in ui.buttons()
        enter(ui)
        ui.tap(book["title"])
        ui.tap(book["offers"]["start"]["label"])
        cancel = ui.buttons()[book["confirm"]]
        ui.tap(t["sheet_cancel"])
        assert t["stale"] in ui.tap(callback=cancel)
        assert not ui.state().get("channel")
        for kind in ("start", "task", "end"):
            enter(ui)
            ui.tap(book["title"])
            offer = ui.state()["broadcast"]["offers"][kind]
            assert offer["detail"] in ui.tap(offer["label"])
            submit = ui.buttons()[book["confirm"]]
            assert t["stale"] in ui.tap(callback=submit, user="73")
            ui.tap(callback=submit)
            after = ui.state()
            assert t["stale"] in ui.tap(callback=submit)
            assert after == ui.state()
        assert after["channel"]["sessions"] == 1
        enter(ui)
        ui.tap(book["title"])
        assert after["broadcast"]["history"][0] in ui.tap(book["log"])


def test_mobile_broadcast_requires_selected_hero_and_current_choice(
    tmp_path, monkeypatch
):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web telegram miniapp")
    user = {"user": {"id": 72}}
    with closing(App(cfg)) as app:
        web = app.registry.channels["local_web"]
        web.telegram_g_start(
            user, {"party": "bay", "world": "Pier", "hero": "Iris", "era": "modern"}
        )
        state = web.telegram_game(user, "bay")
        data = {
            "party": "bay",
            "action": "broadcast_move",
            "hero": "Iris",
            "revision": state["revision"],
            "choice": state["broadcast"]["offers"]["start"]["command"],
        }
        for bad in [{"choice": "finish"}, {"hero": ""}, {"revision": None}]:
            with pytest.raises(ValueError):
                web.telegram_game_action(user, data | bad)
        web.telegram_game_action(user, data)
        with pytest.raises(ValueError):
            web.telegram_game_action(user, data)
        assert web.telegram_game(user, "bay")["channel"]["live"]["ticks"] == 0
