"""Only a private, confirmed and current offer can charge the selected hero."""

import re

import pytest
from test_game_panels import enter
from test_game_panels import panel as panel


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_private_leisure_confirmation(panel, lang):
    with panel(lang) as ui:
        gm = ui.gm
        gm.gm_create("bay", "Quay", "Find a pilot", "Iris")
        labels = gm.lines["leisure"]
        before = ui.state()

        def offer():
            enter(ui)
            ui.tap(ui.t["btn_profile"])
            assert labels["rules"] in ui.tap(labels["title"])
            ui.tap(labels["lottery"])
            prefix = gm.db.execute(
                "SELECT prefix FROM channel_prompts ORDER BY rowid DESC LIMIT 1"
            ).fetchone()[0]
            confirmation = ui.tap(reply=prefix + " 4")
            assert "4" in confirmation and labels["lottery"] in confirmation
            return ui.buttons()[gm.lines["finance"]["confirm"]]

        key = offer()
        ui.tap(ui.t["btn_back"])
        assert ui.t["stale"] in ui.tap(callback=key)
        assert ui.state() == before
        key = offer()
        assert ui.t["stale"] in ui.tap(callback=key, user="73")
        assert ui.state() == before
        answer = ui.tap(callback=key)
        roll = int(re.search(r"\(4\) · (\d+) ·", answer)[1])
        assert 1 <= roll <= 20
        result, delta = (
            ("jackpot", 36)
            if roll == 20
            else ("win", 4)
            if roll >= 15
            else ("loss", -4)
        )
        assert labels[result] in answer and f"{delta:+d}" in answer
        assert ui.state()["coins"] == before["coins"] + delta
        assert ui.t["stale"] in ui.tap(callback=key)
        assert ui.state()["revision"] == before["revision"] + 1


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_save_busy_does_not_claim_a_ticket_or_retry_it(panel, lang, monkeypatch):
    with panel(lang) as ui:
        gm = ui.gm
        gm.gm_create("bay", "Quay", "Find a pilot", "Iris")
        labels = gm.lines["leisure"]
        enter(ui)
        ui.tap(ui.t["btn_profile"])
        ui.tap(labels["title"])
        ui.tap(labels["lottery"])
        prefix = gm.db.execute(
            "SELECT prefix FROM channel_prompts ORDER BY rowid DESC LIMIT 1"
        ).fetchone()[0]
        ui.tap(reply=prefix + " 4")
        key = ui.buttons()[gm.lines["finance"]["confirm"]]
        before = ui.state()
        calls = []

        def locked(*args, **kwargs):
            calls.append(args[2])
            raise ValueError("save_busy")

        monkeypatch.setattr(gm, "panel_action", locked)
        assert ui.t["save_busy"] in ui.tap(callback=key)
        assert ui.state() == before
        assert ui.t["stale"] in ui.tap(callback=key)
        assert calls == ["leisure"] and ui.state() == before
