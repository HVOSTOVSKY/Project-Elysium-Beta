"""Check player-bound transfers through the installed channels."""

from contextlib import closing

import pytest
from test_game_panels import enter
from test_game_panels import panel as panel
from test_workstation_port import prepare

from ely.app import App


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_confirm_deposit_and_cancel_loan(panel, lang):
    with panel(lang) as ui:
        ui.gm.gm_create("bay", "Quay", "Find a pilot", "Iris")
        enter(ui)
        labels = ui.gm.lines["finance"]

        def ask(action, amount):
            ui.tap(labels[action])
            prefix = ui.gm.db.execute(
                "SELECT prefix FROM channel_prompts ORDER BY rowid DESC LIMIT 1"
            ).fetchone()[0]
            quote = ui.tap(reply=prefix + " " + str(amount))
            assert labels[action] in quote and str(amount) in quote
            return ui.buttons()[labels["confirm"]]

        ui.tap(ui.t["btn_inventory"])
        assert labels["cash"] in ui.tap(labels["title"])
        before = ui.state()
        submit = ask("bank_loan", 100)
        ui.tap(ui.t["btn_back"])
        assert ui.t["stale"] in ui.tap(callback=submit)
        assert ui.state() == before
        enter(ui)
        ui.tap(ui.t["btn_inventory"])
        ui.tap(labels["title"])
        submit = ask("deposit", 8)
        assert ui.t["stale"] in ui.tap(callback=submit, user="73")
        assert ui.state() == before
        ui.tap(callback=submit)
        after = ui.state()
        assert after["simulation"]["account"] == 8 and after["coins"] == 4
        assert ui.t["stale"] in ui.tap(callback=submit)
        assert ui.state() == after


def test_web_wallet_rechecks_actor_amount_and_revision(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web telegram miniapp")
    user = {"user": {"id": 72}}
    with closing(App(cfg)) as app:
        web = app.registry.channels["local_web"]
        web.telegram_g_start(user, {"party": "bay", "world": "Port", "hero": "Iris"})
        s = web.telegram_game(user, "bay")
        assert {o["key"] for o in s["banking"]["operations"]} == {"deposit", "bank_loan"}
        request = {
            "action": "bank_move", "operation": "deposit", "hero": "Iris",
            "amount": "9", "revision": s["revision"], "party": "bay",
        }
        for bad in ({"hero": ""}, {"amount": "13"}, {"operation": "work"}, {"revision": None}):
            with pytest.raises(ValueError):
                web.telegram_game_action(user, request | bad)
        web.telegram_game_action(user, request)
        with pytest.raises(ValueError):
            web.telegram_game_action(user, request)
        updated = web.telegram_game(user, "bay")
        assert updated["simulation"]["account"] == 9 and updated["coins"] == 3


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_cashbox_confirmation_is_single_use(panel, lang):
    with panel(lang) as ui:
        ui.gm.gm_create("bay", "Quay", "Find a pilot", "Iris")
        ui.gm.gm_create("bay", player="two", name="Kai", role="student")
        enter(ui)
        labels = ui.gm.lines["finance"]
        ui.tap(ui.t["btn_inventory"])
        assert labels["family_cash"] in ui.tap(labels["title"])
        ui.tap(labels["purse_in"])
        prefix = ui.gm.db.execute(
            "SELECT prefix FROM channel_prompts ORDER BY rowid DESC LIMIT 1"
        ).fetchone()[0]
        ui.tap(reply=prefix + " 5")
        submit = ui.buttons()[labels["confirm"]]
        before = ui.state()
        assert ui.t["stale"] in ui.tap(callback=submit, user="73")
        assert ui.state() == before
        ui.tap(callback=submit)
        after = ui.state()
        assert after["family_cash"] == 5 and after["coins"] == before["coins"] - 5
        assert ui.t["stale"] in ui.tap(callback=submit)
        assert ui.state() == after
