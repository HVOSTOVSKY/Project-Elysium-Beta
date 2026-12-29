"""A caption is a party action and requires the current hero and confirmation."""

from contextlib import closing

import pytest
from test_game_panels import enter
from test_game_panels import panel as panel
from test_workstation_port import prepare

from ely.app import App
from ely.i18n import pack


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_post_confirmation(panel, lang):
    with panel(lang) as ui:
        gm, t = ui.gm, ui.t
        gm.gm_create("bay", "Pier", "Find a pilot", "Iris", era="modern")
        enter(ui)
        before = ui.state()
        book = before["social"]
        assert pack(lang)["mini"]["moves"]["social"] == book["title"]
        assert book["summary"] in ui.tap(book["title"])
        offer = book["offers"]["announce"]

        def submit():
            assert offer["hint"] in ui.tap(offer["label"])
            prefix = gm.db.execute(
                "SELECT prefix FROM channel_prompts ORDER BY rowid DESC LIMIT 1"
            ).fetchone()[0]
            assert "Pier at dusk" in ui.tap(reply=prefix + " Pier at dusk")
            return ui.buttons()[book["confirm"]]

        cancelled = submit()
        ui.tap(t["sheet_cancel"])
        assert t["stale"] in ui.tap(callback=cancelled)
        assert ui.state() == before
        enter(ui)
        ui.tap(book["title"])
        confirm = submit()
        assert t["stale"] in ui.tap(callback=confirm, user="73")
        assert "Pier at dusk" in ui.tap(callback=confirm)
        assert t["stale"] in ui.tap(callback=confirm)
        assert len(ui.state()["channel"]["posts"]) == 1
        enter(ui)
        assert "Pier at dusk" in ui.tap(book["title"])


def test_feed_requires_current_actor_and_nonempty_caption(tmp_path, monkeypatch):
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
            "action": "social_move",
            "hero": "Iris",
            "revision": state["revision"],
            "choice": state["social"]["offers"]["post"]["command"],
            "caption": "Night ferry",
        }
        for bad in [
            {"hero": ""},
            {"revision": None},
            {"choice": "post"},
            {"caption": " "},
            {"caption": "x" * 81},
            {"caption": []},
            {"caption": "a\nb"},
        ]:
            with pytest.raises(ValueError):
                web.telegram_game_action(user, data | bad)
        web.telegram_game_action(user, data)
        with pytest.raises(ValueError):
            web.telegram_game_action(user, data)
        assert "Night ferry" in web.telegram_game(user, "bay")["social"]["feed"][0]


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_meeting_confirmation_and_cancellation_without_caption(panel, lang):
    with panel(lang) as ui:
        gm = ui.gm
        gm.gm_create("bay", "Pier", "Find a pilot", "Iris", era="modern")
        for move in ("standing town|-70", "wait 480m", "wait 480m", "wait 480m"):
            gm.gm_act("bay", move, ui.state()["revision"])
        before = ui.state()
        book = before["social"]
        meeting = book["offers"]["meetup"]
        enter(ui)
        ui.tap(book["title"])
        assert meeting["detail"] in ui.tap(meeting["label"])
        ui.tap(ui.t["sheet_cancel"])
        assert ui.state() == before
        ui.tap(meeting["label"])
        accept = ui.buttons()[book["confirm"]]
        assert ui.t["stale"] in ui.tap(callback=accept, user="73")
        assert meeting["detail"] in ui.tap(callback=accept)
        assert ui.state()["coins"] - before["coins"] == 2000
        assert ui.t["stale"] in ui.tap(callback=accept)
        assert ui.state()["channel"]["meetings"] == 1


def test_archive_opens_from_telegram_and_returns_to_feed(panel):
    with panel("en") as ui:
        gm = ui.gm
        gm.gm_create("bay", "Pier", "Find a pilot", "Iris", era="modern")
        command = gm.local_command(
            gm._read("bay"), "Positive article: Bay | Ferry back in service"
        )
        gm.gm_act("bay", command, ui.state()["revision"])
        before = ui.state()
        enter(ui)
        book = before["social"]
        ui.tap(book["title"])
        assert "Ferry back in service" in ui.tap(book["press"])
        assert book["summary"] in ui.tap(book["title"]).replace("\\\n", "\n")
        assert ui.state() == before


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_rival_challenge_preview_and_single_use(panel, lang):
    with panel(lang) as ui:
        gm = ui.gm
        gm.gm_create("bay", "Pier", "Find a pilot", "Iris", era="modern")
        move = gm.local_command(gm._read("bay"), "Rival: Uma")
        gm.gm_act("bay", move, ui.state()["revision"])
        enter(ui)
        book = ui.state()["social"]
        ui.tap(book["title"])
        action = book["offers"]["challenge"]
        assert action["detail"] in ui.tap(action["label"])
        token = ui.buttons()[book["confirm"]]
        assert ui.t["stale"] in ui.tap(callback=token, user="73")
        ui.tap(callback=token)
        assert ui.state()["channel"]["rival"]["war"] == 1
        assert ui.t["stale"] in ui.tap(callback=token)
        assert len(ui.state()["channel"]["posts"]) == 1
