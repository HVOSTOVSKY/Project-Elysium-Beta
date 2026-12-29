"""Exercise the shared academic board through Telegram and the desktop backend."""

from contextlib import closing

import pytest
from test_game_panels import enter
from test_game_panels import panel as panel
from test_workstation_port import prepare

from ely.app import App


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_telegram_enrollment_and_assignment_callbacks(panel, lang):
    with panel(lang) as ui:
        gm = ui.gm
        gm.gm_create("bay", "Quay", "Find a pilot", "Iris")
        labels = gm.lines["education"]

        def open_board():
            enter(ui)
            ui.tap(ui.t["btn_inventory"])
            return ui.tap(labels["title"])

        assert labels["university"] in open_board()
        enroll = ui.buttons()[labels["enroll"] + " · " + labels["university"]]
        assert ui.t["stale"] in ui.tap(callback=enroll, user="73")
        ui.tap(callback=enroll)
        data = ui.state()["education"]
        assert data["kind"] == "university" and data["stipend"] == 2000
        assert ui.t["stale"] in ui.tap(callback=enroll)
        gm.panel_action(
            "bay",
            ui.state()["revision"],
            "records",
            {
                "text": "subject Iris: History 20\nhomework Iris: History essay | tomorrow"
            },
        )
        assert "History essay" in open_board()
        submit = ui.buttons()[labels["submit"] + " · History essay"]
        assert ui.t["stale"] in ui.tap(callback=submit, user="73")
        assert not ui.state()["education"]["homework"][0]["done"]
        ui.tap(callback=submit)
        assert ui.state()["education"]["homework"][0]["done"]
        assert ui.t["stale"] in ui.tap(callback=submit)


def test_desktop_academic_choices_are_personal_and_single_use(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web gm")
    with closing(App(cfg)) as app:
        gm = app.registry.plugins["gm"].instance
        web = app.registry.plugins["local_web"].instance
        gm.gm_create("bay", "Quay", "Find a pilot", "Iris")
        gm.gm_create("bay", player="two", name="Kai")
        before = web.game_state("bay", "Kai")
        web.game_act(
            {
                "party": "bay",
                "action": "education",
                "hero": "Kai",
                "revision": before["revision"],
            }
        )
        data = web.game_state("bay", "Kai")
        card = data["choice_card"]
        assert "choice_card" not in web.game_state("bay", "Iris")
        request = {
            "party": "bay",
            "action": "choice_card",
            "hero": "Kai",
            "revision": data["revision"],
            "index": 1,
            "tag": card["tag"],
        }
        for change in (
            {"hero": "Iris"},
            {"hero": ""},
            {"revision": None},
            {"index": True},
            {"index": -1},
        ):
            with pytest.raises(ValueError):
                web.game_act(request | change)
        web.game_act(request)
        assert web.game_state("bay", "Kai")["education"]["kind"] == "college"
        assert not web.game_state("bay", "Iris").get("education")
        with pytest.raises(ValueError):
            web.game_act(request)


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_academy_next_lesson_reuses_neither_menu_nor_player(panel, lang):
    with panel(lang) as ui:
        gm = ui.gm
        gm.gm_create("bay", "Quay", "Find a pilot", "Iris")
        labels = gm.lines["education"]
        enter(ui)
        ui.tap(ui.t["btn_inventory"])
        ui.tap(labels["title"])
        assert labels["medicine"] in ui.tap(ui.t["btn_more"])
        ui.tap(labels["academy"] + " · " + labels["medicine"])
        assert ui.state()["academy"]["course"] == "medicine"
        caption = labels["practicum"] + " · " + labels["medicine"]
        first = ui.buttons()[caption]
        assert ui.t["stale"] in ui.tap(callback=first, user="73")
        ui.tap(callback=first)
        second = ui.buttons()[caption]
        assert first != second
        assert ui.t["stale"] in ui.tap(callback=first)
        assert ui.state()["academy"]["progress"] == 10
        ui.tap(callback=second)
        assert ui.state()["academy"]["progress"] == 20
        assert labels["medicine"] in ui.tap(labels["title"])
        ui.tap(labels["withdraw"] + " · " + labels["medicine"])
        confirm = ui.buttons()[labels["confirm_exit"] + " · " + labels["medicine"]]
        assert ui.state()["academy"]["progress"] == 20
        ui.tap(labels["stay"] + " · " + labels["medicine"])
        assert ui.t["stale"] in ui.tap(callback=confirm)
        assert ui.state()["academy"]["progress"] == 20
