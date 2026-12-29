"""Work from the Telegram inventory and reject stale or foreign callback buttons."""

import pytest
from test_game_panels import enter
from test_game_panels import panel as panel


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_jobs_bound_to_player_and_turn(panel, lang):
    with panel(lang) as ui:
        gm = ui.gm
        gm.gm_create("bay", "Quay", "Find a pilot", "Iris")
        s = ui.state()
        gm.panel_action(
            "bay",
            s["revision"],
            "records",
            {"text": f"vacancy: Porter | {s['location']} | 0-24 | 85"},
        )
        labels = gm.lines["finance"]

        def board():
            enter(ui)
            ui.tap(ui.t["btn_inventory"])
            return ui.tap(labels["jobs"])

        assert "Porter" in board()
        hire = next(b for b in ui.buttons() if "Porter" in b)
        ui.tap(hire)
        before = ui.state()
        assert before["job"]["name"] == "Porter"
        assert labels["shifts"] in board()
        cb = ui.buttons()[labels["shift_job"] + " · Porter"]
        assert ui.t["stale"] in ui.tap(callback=cb, user="73")
        assert ui.state() == before
        ui.tap(callback=cb)
        paid = ui.state()
        assert paid["coins"] == before["coins"] + 85 and paid["job"]["experience"] == 1
        assert ui.t["stale"] in ui.tap(callback=cb)
        assert ui.state() == paid
        board()
        ui.tap(labels["quit_job"] + " · Porter")
        assert not ui.state().get("job")


def test_desktop_chooses_exact_contract_and_hero(tmp_path, monkeypatch):
    from contextlib import closing

    from test_workstation_port import prepare

    from ely.app import App

    cfg = prepare(tmp_path, monkeypatch, "local_web gm")
    with closing(App(cfg)) as app:
        gm = app.registry.plugins["gm"].instance
        web = app.registry.plugins["local_web"].instance
        gm.gm_create("bay", "Quay", "Find a pilot", "Iris")
        gm.gm_create("bay", player="two", name="Kai")
        s = web.game_state("bay", "Kai")
        gm.panel_action(
            "bay",
            s["revision"],
            "records",
            {"text": "job Kai: Guard | 0-24 | 100\ngig Kai: Runner | 0-24 | 60"},
        )
        before = web.game_state("bay", "Kai")
        assert [j["name"] for j in before["party_life"]["jobs"]] == ["Guard", "Runner"]
        assert not web.game_state("bay", "Iris")["party_life"]["jobs"]
        data = {
            "action": "job_shift",
            "party": "bay",
            "hero": "Kai",
            "value": "Runner",
            "revision": before["revision"],
        }
        for change in (
            {"value": "Other"},
            {"hero": "Iris"},
            {"hero": ""},
            {"revision": None},
        ):
            with pytest.raises(ValueError):
                web.game_act(data | change)
        web.game_act(data)
        paid = web.game_state("bay", "Kai")
        assert paid["coins"] == before["coins"] + 60
        assert [j["name"] for j in paid["party_life"]["jobs"]] == ["Guard"]
        web.game_act(
            data
            | {"action": "job_quit", "value": "Guard", "revision": paid["revision"]}
        )
        assert not web.game_state("bay", "Kai")["party_life"]["jobs"]


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_shift_alarm_clock_and_job_callbacks(panel, lang):
    with panel(lang) as ui:
        gm = ui.gm
        gm.gm_create("bay", "Quay", "Find a pilot", "Iris")
        gm.panel_action(
            "bay",
            ui.state()["revision"],
            "records",
            {"text": "job Iris: Cook | 8-15 | 85 | Swan Inn"},
        )
        enter(ui)
        t = ui.t
        assert "Cook" in ui.tap(t["btn_clock"])
        wake = ui.buttons()[t["clock_wake"].format(time="07:00")]
        off = ui.buttons()[t["clock_off"]]
        assert t["stale"] in ui.tap(callback=wake, user="73")
        ui.tap(callback=off)
        assert not ui.state().get("work_alarm")
        enter(ui)
        ui.tap(t["btn_inventory"])
        labels = gm.lines["finance"]
        ui.tap(labels["jobs"])
        action = next(
            name for name in ui.buttons() if name.startswith(labels["wake_on"])
        )
        ui.tap(action)
        assert ui.state()["work_alarm"]["time"] == "07:00"
        assert t["stale"] in ui.tap(callback=wake)
        enter(ui)
        ui.tap(t["btn_clock"])
        ui.tap(t["clock_wake"].format(time="07:00"))
        assert ui.state()["simulation"]["minutes"] == 420
        assert "Cook" in ui.state()["last"] and "⏰" in ui.state()["last"]
