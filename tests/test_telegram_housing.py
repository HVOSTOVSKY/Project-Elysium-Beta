"""Check rental offers and storage using player-bound buttons and web requests."""

from contextlib import closing

import pytest
from test_game_panels import enter
from test_game_panels import panel as panel
from test_workstation_port import prepare

from ely.app import App


@pytest.mark.parametrize("locale", ("en", "ru", "ja", "zh"))
def test_lease_confirmation_and_room_transfer(panel, locale):
    with panel(locale) as ui:
        gm = ui.gm
        gm.gm_create("bay", "Pier", "Leave the bay", "Iris")
        gm.gm_act("bay", "borrow 500|Jo", 0)
        labels = gm.lines["residence"]

        def open_home():
            ui.tap(ui.t["btn_inventory"])
            return ui.tap(labels["title"])

        def press(prefix):
            return ui.tap(next(k for k in ui.buttons() if k.startswith(prefix)))

        def quote():
            enter(ui)
            open_home()
            ui.tap(labels["districts"][0])
            detail = press(labels["types"][2])
            assert "450" in detail and labels["rooms"][4] in detail
            return ui.buttons()[labels["confirm"]]

        before = ui.state()
        cancel = quote()
        ui.tap(ui.t["btn_back"])
        assert ui.t["stale"] in ui.tap(callback=cancel)
        assert ui.state() == before
        submit = quote()
        assert ui.t["stale"] in ui.tap(callback=submit, user="73")
        ui.tap(callback=submit)
        assert ui.state()["home"]["weekly"] == 450
        assert ui.state()["coins"] == 62
        assert ui.t["stale"] in ui.tap(callback=submit)
        enter(ui)
        open_home()
        press(labels["types"][2])
        press(labels["go"])
        open_home()
        ui.tap(labels["rooms"][4])
        ration = gm.lines["panel"]["goods"]["ration"]
        press(labels["stash"] + " · " + ration)
        assert ui.state()["home"]["rooms"]["Кухня"] == {"ration": 1}
        open_home()
        ui.tap(labels["rooms"][4])
        press(labels["take"] + " · " + ration)
        assert ui.state()["bag"]["ration"] == 3


def test_mini_home_enforces_actor_revision_and_quote(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web telegram miniapp")
    user = {"user": {"id": 72}}
    with closing(App(cfg)) as app:
        web = app.registry.channels["local_web"]
        web.telegram_g_start(user, {"party": "bay", "world": "Pier", "hero": "Iris"})
        s = web.telegram_game(user, "bay")
        request = {"action":"home_move", "section":"d0", "choice":"c2", "party":"bay",
                   "hero":"Iris", "revision":s["revision"], "cost":0}
        with pytest.raises(ValueError):
            web.telegram_game_action(user, request)
        web.telegram_game_action(user, request | {"action":"borrow 500|Jo"})
        current = web.telegram_game(user, "bay")
        assert current["residence"]["groups"][0]["items"][2]["enabled"]
        for invalid in ({"hero":""}, {"revision":None}, {"revision":s["revision"]}, {"choice":"c4"}):
            with pytest.raises(ValueError):
                web.telegram_game_action(user, request | {"revision":current["revision"]} | invalid)
        web.telegram_game_action(user, request | {"revision":current["revision"]})
        assert web.telegram_game(user, "bay")["hero"]["money"] == "62"


@pytest.mark.parametrize("locale", ("ru", "en", "ja", "zh"))
def test_opening_room_button_and_stale_travel(panel, locale):
    with panel(locale) as ui:
        gm = ui.gm
        s = gm.start_blueprint("bay", {
            "hero": "Iris", "world": "Pink room", "premise": "I live alone.",
            "era": "modern", "map_free": False,
        })
        home = s["home"]
        labels = gm.lines["residence"]
        enter(ui)
        ui.tap(ui.t["btn_inventory"])
        ui.tap(labels["title"])
        ui.tap(labels["rooms"][4])
        button = next(k for k in ui.buttons() if k.startswith(labels["enter"]))
        stale = ui.buttons()[button]
        ui.tap(button)
        assert ui.state()["location"] == home["floor"]["Кухня"]
        assert ui.state()["minute"] == 1
        assert ui.t["stale"] in ui.tap(callback=stale)
        assert ui.state()["revision"] == 1


@pytest.mark.parametrize("locale", ("en", "ru", "ja", "zh"))
def test_hiding_and_confirmed_search(panel, locale):
    with panel(locale) as ui:
        gm = ui.gm
        gm.start_blueprint("bay", {
            "hero": "Iris", "world": "Pink room", "premise": "I live alone.",
            "era": "modern", "map_free": False,
        })
        labels = gm.lines["residence"]

        def open_home():
            enter(ui)
            ui.tap(ui.t["btn_inventory"])
            ui.tap(labels["title"])
            state = ui.state()
            place = gm.panel_view(state, state)["residence"]["groups"][0]
            ui.tap(place["title"])

        open_home()
        ask = ui.buttons()[labels["hide"]]
        assert ui.t["stale"] in ui.tap(callback=ask, user="73")
        assert labels["hint"] in ui.tap(callback=ask)
        prefix = gm.db.execute("SELECT prefix FROM channel_prompts ORDER BY rowid DESC LIMIT 1").fetchone()[0]
        assert "Red folder" not in ui.tap(reply=prefix + " Red folder")
        assert ui.state()["hidden_count"] == 1
        assert ui.t["stale"] in ui.tap(callback=ask)
        open_home()
        assert labels["warning_search"] in ui.tap(labels["search"])
        cancelled = ui.buttons()[labels["confirm"]]
        ui.tap(ui.t["btn_back"])
        assert ui.t["stale"] in ui.tap(callback=cancelled)
        open_home()
        ui.tap(labels["search"])
        submit = ui.buttons()[labels["confirm"]]
        before = ui.state()["revision"]
        ui.tap(callback=submit)
        assert ui.state()["revision"] == before + 1
        assert ui.t["stale"] in ui.tap(callback=submit)
        open_home()
        assert labels["search"] not in ui.buttons()


def test_web_hidden_notes_are_not_returned(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web telegram miniapp")
    user = {"user": {"id": 72}}
    with closing(App(cfg)) as app:
        web = app.registry.channels["local_web"]
        web.telegram_g_start(user, {"party": "bay", "world": "Pier", "hero": "Iris"})

        def move(**args):
            current = web.telegram_game(user, "bay")
            data = {"hero": "Iris", "party": "bay", "action": "home_move",
                    "revision": current["revision"], "section": "place"}
            web.telegram_game_action(user, data | args)

        move(action="borrow 500|Jo")
        move(section="d0", choice="c2")
        move(choice="return")
        for bad in ("", " ", "x" * 121, "line\nbreak", ["item"]):
            with pytest.raises(ValueError):
                move(choice="hide", note=bad)
        move(choice="hide", note="Green folder")
        after = web.telegram_game(user, "bay")
        assert "Green folder" not in str(after)
        assert "26%" in after["residence"]["summary"]
        with pytest.raises(ValueError):
            move(choice="hide", note="Green folder")
        move(choice="search")
        with pytest.raises(ValueError):
            move(choice="search")
