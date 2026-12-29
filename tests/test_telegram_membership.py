"""Confirm, cancel and reject out-of-date personal faction decisions."""

from contextlib import closing

import pytest
from test_game_panels import enter
from test_game_panels import panel as panel
from test_workstation_port import prepare

from ely.app import App
from ely.core.scope import reset_scope, set_scope


def guild(gm):
    gm.gm_create("bay", "Pier", "Find a pilot", "Iris")
    gm.panel_action("bay", 0, "hero_add", {"name": "Kai"})
    gm.gm_act("bay", "faction Guild | Sailors | Rescue", 1)


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_review_and_cancel(panel, lang):
    with panel(lang) as ui:
        guild(ui.gm)
        before = ui.state()
        book = ui.gm.lines["membership"]

        def review():
            enter(ui)
            ui.tap(book["title"])
            assert "Rescue" in ui.tap("Guild")
            assert "Iris" in ui.tap(book["join"])
            return ui.buttons()[book["confirm"]]

        stale = review()
        ui.tap(ui.t["sheet_cancel"])
        assert ui.t["stale"] in ui.tap(callback=stale)
        assert before == ui.state()
        join = review()
        assert ui.t["stale"] in ui.tap(callback=join, user="73")
        assert "Guild" in ui.tap(callback=join)
        assert ui.t["stale"] in ui.tap(callback=join)
        assert ui.state()["memberships"]["Guild"]["rank"] == 0


def test_web_revision_and_actor(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web telegram miniapp")
    user = {"user": {"id": 72}}
    with closing(App(cfg)) as app:
        web = app.registry.channels["local_web"]
        gm = app.registry.plugins["gm"].instance
        scope = set_scope("telegram:72")
        try:
            guild(gm)
        finally:
            reset_scope(scope)
        state = web.telegram_game(user, "bay")
        data = {
            "party": "bay",
            "hero": "Iris",
            "revision": state["revision"],
            "action": "membership_move",
            "choice": state["membership"]["groups"][0]["offers"]["join"]["command"],
        }
        for bad in [{"hero": "Kai"}, {"revision": None}, {"choice": "faction Guild"}]:
            with pytest.raises(ValueError):
                web.telegram_game_action(user, data | bad)
        web.telegram_game_action(user, data)
        with pytest.raises(ValueError):
            web.telegram_game_action(user, data)
