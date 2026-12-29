"""Check scoped Telegram buttons and the selected player's web exchange."""

from contextlib import closing

import pytest
from test_game_panels import enter
from test_game_panels import panel as panel
from test_workstation_port import prepare

from ely.app import App


def start(gm):
    return gm.start_blueprint(
        "bay",
        {"world": "Market", "hero": "Iris", "premise": "Barter only.", "era": "modern"},
    )


@pytest.mark.parametrize("locale", ["ru", "en", "ja", "zh"])
def test_barter_button_has_a_single_owner_and_revision(panel, locale):
    with panel(locale) as ui:
        gm = ui.gm
        s = start(gm)
        labels = gm.lines["panel"]
        enter(ui)
        ui.tap(ui.t["btn_inventory"])
        assert gm.lines["finance"]["title"] not in ui.buttons()
        caption = next(
            b for b in ui.buttons() if labels["goods"]["ration"] + " → " in b
        )
        cb = ui.buttons()[caption]
        assert ui.t["stale"] in ui.tap(callback=cb, user="73")
        assert ui.state()["revision"] == s["revision"]
        ui.tap(callback=cb)
        after = ui.state()
        assert after["bag"]["ration"] == 2 and after["bag"]["water"] == 1
        assert ui.t["stale"] in ui.tap(callback=cb)
        assert ui.state() == after


def test_selected_hero_exchange_uses_only_visible_terms(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web gm")
    with closing(App(cfg)) as app:
        gm = app.registry.plugins["gm"].instance
        web = app.registry.plugins["local_web"].instance
        start(gm)
        gm.gm_hero("bay", "p2", "Kai")
        s = web.game_state("bay", "Iris")
        assert "shop_card" not in s and not s["hero"]["wallet"]["line"]
        assert not web.game_state("bay", "Kai")["choice_card"]["варианты"][0][
            "available"
        ]
        req = {
            "action": "choice_card",
            "party": "bay",
            "hero": "Iris",
            "revision": s["revision"],
            "index": 0,
            "tag": s["choice_card"]["tag"],
        }
        for bad in ({"hero": "Kai"}, {"revision": None}, {"index": -1}):
            with pytest.raises(ValueError):
                web.game_act(req | bad)
        web.game_act(req | {"take": "sword", "count": 10})
        assert web.game_state("bay", "Iris")["bag"]["water"] == 1
        assert not web.game_state("bay", "Kai")["bag"]
        with pytest.raises(ValueError):
            web.game_act(req)
