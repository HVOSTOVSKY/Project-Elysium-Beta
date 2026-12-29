"""A player confirms a shared story decision from the selected hero's menu."""

import pytest
from test_game_panels import enter
from test_game_panels import panel as panel

from ely.i18n import pack


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_record_reopen_and_cancel(panel, lang):
    with panel(lang) as ui:
        gm, t = ui.gm, ui.t
        gm.gm_create("bay", "Pier", "Find a pilot", "Iris")
        gm.gm_act("bay", "injury arm|2", 0)
        gm.gm_act("bay", "illness Fever|2", 1)
        enter(ui)
        before = ui.state()
        book = before["dilemmas"]

        assert pack(lang)["mini"]["moves"]["crisis"] == book["title"]
        (row,) = book["open"]
        assert row["title"] in ui.tap(book["title"])

        def compose():
            assert row["prompt"] in ui.tap(row["title"])
            prefix = gm.db.execute(
                "SELECT prefix FROM channel_prompts ORDER BY rowid DESC LIMIT 1"
            ).fetchone()[0]
            assert "Call Jo" in ui.tap(reply=prefix + " Call Jo")
            return ui.buttons()[book["confirm"]]

        cancelled = compose()
        ui.tap(t["sheet_cancel"])
        assert t["stale"] in ui.tap(callback=cancelled)
        assert before == ui.state()
        enter(ui)
        ui.tap(book["title"])
        submit = compose()
        assert t["stale"] in ui.tap(callback=submit, user="73")
        assert "Call Jo" in ui.tap(callback=submit)
        after = ui.state()
        assert after["crisis_log"][-1]["outcome"] == "Call Jo"
        assert t["stale"] in ui.tap(callback=submit)
        enter(ui)
        assert "Call Jo" in ui.tap(book["title"])
        ui.tap(book["again"] + " · " + row["title"])
        ui.tap(book["confirm"])
        assert ui.state()["simulation"]["crises"] == before["simulation"]["crises"]


def test_mobile_story_requires_actor_revision_and_matching_choice(
    tmp_path, monkeypatch
):
    from contextlib import closing

    from test_workstation_port import prepare

    from ely.app import App

    cfg = prepare(tmp_path, monkeypatch, "gm local_web telegram miniapp")
    user = {"user": {"id": 72}}
    with closing(App(cfg)) as app:
        web = app.registry.channels["local_web"]
        web.telegram_g_start(user, {"party": "bay", "world": "Pier", "hero": "Iris"})
        for move in ["injury arm|2", "illness Fever|2"]:
            rev = web.telegram_game(user, "bay")["revision"]
            web.telegram_game_action(
                user, {"party": "bay", "hero": "Iris", "action": move, "revision": rev}
            )
        state = web.telegram_game(user, "bay")
        (row,) = state["dilemmas"]["open"]
        assert any(row["title"] in s for s in state["hero"]["state"])
        data = {
            "party": "bay",
            "hero": "Iris",
            "revision": state["revision"],
            "action": "crisis_move",
            "choice": row["command"],
            "outcome": "Ask Jo",
        }
        for invalid in [
            {"hero": ""},
            {"revision": None},
            {"choice": "finish the campaign"},
            {"outcome": ["invalid"]},
            {"outcome": "a" * 121},
            {"outcome": ""},
        ]:
            with pytest.raises(ValueError):
                web.telegram_game_action(user, data | invalid)
        web.telegram_game_action(user, data)
        with pytest.raises(ValueError):
            web.telegram_game_action(user, data)
        saved = web.telegram_game(user, "bay")
        assert saved["dilemmas"]["closed"][0]["outcome"] == "Ask Jo"
        assert saved["revision"] == state["revision"] + 1
