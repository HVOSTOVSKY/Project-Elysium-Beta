"""Resuming a saved table should orient players without replaying a turn."""

import json
import time
from contextlib import closing
from unittest.mock import Mock

import pytest
from test_game_assistant import pair
from test_game_direction import crowded_pier
from test_game_session_tools import call, identity
from test_telegram_sheet import populate, select
from test_telegram_topics import bot as bot
from test_workstation_port import prepare

from ely.app import App
from ely.core.scope import current_scope


def pause(gm, seconds=10801, key="pier"):
    assert gm.db.execute(
        "UPDATE gm_activity SET ts=? WHERE scope=? AND campaign=?",
        (time.time() - seconds, current_scope(), key),
    ).rowcount


def act(gm, command, key="pier"):
    return json.loads(gm.gm_act(key, command, gm._read(key)["turn"]))


@pytest.mark.parametrize(
    "locale,label",
    [("en", "Previously"), ("ru", "Ранее"), ("ja", "前回"), ("zh", "前情")],
)
def test_return(tmp_path, monkeypatch, locale, label):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web telegram miniapp")
    cfg.locale = locale
    with closing(App(cfg)) as app, identity("default"):
        web = pair(app)
        gm = web._gm()
        gm.gm_scene("pier", "Light the beacon")
        gm.gm_npc("pier", "Bo", wants="Secret bargain")
        gm.gm_npc("pier", "Nell", place="Hill")
        assert "recap" not in web.game_state("pier", "Kai")
        act(gm, "wait 1m")
        saved = gm._read("pier")
        pause(gm, 10790)
        assert "recap" not in web.game_state("pier", "Kai")
        pause(gm, 10800)
        summary = web.game_state("pier", "Kai")["recap"]
        assert label in summary[0]
        body = " ".join(summary)
        assert all(
            k in body for k in ("Kai", "Bo", "Light the beacon", saved["location"])
        )
        assert all(k not in body for k in ("Nell", "Secret bargain", "{", "}"))
        assert len(body) < 1450
        assert "Iris" in " ".join(call(app, "gm_select", campaign="pier")["recap"])
        assert web.game_state("pier", "Kai")["recap"] == summary
        assert "recap" not in web.game_state("garden", "Iris")
        with identity("telegram:72"):
            assert "recap" not in web.game_state("pier", "Kai")
        assert gm._read("pier") == saved
        act(gm, "wait 1m")
        assert "recap" not in web.game_state("pier", "Kai")


def test_retry_after_restart(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web telegram miniapp")
    cfg.locale = "en"
    with closing(App(cfg)) as app:
        gm = pair(app)._gm()
        crowded_pier(gm)
        gm.gm_mode("pier", "narrated")
        pause(gm)
        app.llm.chat_json = Mock(return_value={})
        state = act(gm, "wait 5m")
        assert state.get("scene_retry")
        messages = app.llm.chat_json.call_args.args[0]
        previous = json.loads(messages[-1]["content"])["after_break"]
        assert "Light the beacon" in str(previous)
        assert "after_break" in messages[0]["content"]
    with closing(App(cfg)) as app:
        gm = app.registry.plugins["gm"].instance
        app.llm.chat_json = Mock(return_value={"narration": "A gull cries."})
        reply = json.loads(gm.retry_narration("pier", state["revision"]))
        assert reply["narration"] == "A gull cries."
        assert (
            json.loads(app.llm.chat_json.call_args.args[0][-1]["content"])[
                "after_break"
            ]
            == previous
        )
        act(gm, "wait 1m")
        assert app.llm.chat_json.call_count == 2
        assert "after_break" not in json.loads(
            app.llm.chat_json.call_args.args[0][-1]["content"]
        )


def test_telegram_seat(bot):
    with bot() as c:
        populate(c)
        gm = c.app.registry.plugins["gm"].instance
        with identity("telegram:72#t7"):
            act(gm, "wait 1m", "crew")
            pause(gm, key="crew")
        select(c)
        body = c.tap(c.t["btn_sit"], room=72)
        assert "Jo" in body and "Ранее" in body


def test_private_events_and_effects(tmp_path, monkeypatch):
    from plugins.gm import chronicle
    from plugins.gm.campaigns import Party

    cfg = prepare(tmp_path, monkeypatch, "gm local_web telegram miniapp")
    cfg.locale = "en"
    with closing(App(cfg)) as app:
        web = pair(app)
        gm = web._gm()
        gm.play("pier", "I drink three beers.", gm._read("pier")["turn"], hero="Kai")
        state = gm._read("pier")
        party = Party(state)
        chronicle.add(party, "Midnight at the lighthouse")
        chronicle.add(party, "Hidden compass", visibility="тайно")
        chronicle.add(party, "Notes for the director", kind="gm_note")
        gm.db.execute(
            "UPDATE gm_campaign SET world=? WHERE scope=? AND campaign='pier'",
            (json.dumps(state), current_scope()),
        )
        pause(gm)
        effect = gm.lines["effects"]["alcohol"][2]
        for hero in ("Kai", "Iris"):
            body = " ".join(web.game_state("pier", hero)["recap"])
            assert "Midnight at the lighthouse" in body
            assert "Hidden compass" not in body and "Notes for the director" not in body
            assert body.count(effect) == (1 if hero == "Kai" else 0)


@pytest.mark.parametrize("long_break", [True, False])
def test_retry_after_rewind_uses_the_original_move_time(tmp_path, monkeypatch, long_break):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web")
    with closing(App(cfg)) as app:
        gm = pair(app)._gm()
        gm.gm_scene("pier", "Light the beacon")
        act(gm, "wait 1m")
        gm.gm_mode("pier", "narrated")
        pause(gm, 10801 if long_break else 15)
        app.llm.chat_json = Mock(return_value={})
        pending = act(gm, "wait 5m")
        assert pending.get("scene_retry")
        request = json.loads(app.llm.chat_json.call_args.args[0][-1]["content"])
        assert ("after_break" in request) == long_break
        history = gm._read("pier")["history"]
        for _ in range(3):
            moved = act(gm, "wait 12m")
        gm.rewind("pier", moved["revision"], steps=3)

    with closing(App(cfg)) as app:
        gm = app.registry.plugins["gm"].instance
        saved = gm._read("pier")
        assert saved["history"] == history
        assert saved["turn"] > moved["revision"]
        app.llm.chat_json = Mock(return_value={"narration": "A gull cries."})
        stale = gm.retry_narration("pier", pending["revision"])
        assert json.loads(stale)["error"] == "stale"
        app.llm.chat_json.assert_not_called()
        reply = json.loads(gm.retry_narration("pier", saved["turn"]))
        assert reply["narration"] == "A gull cries."
        retry = json.loads(app.llm.chat_json.call_args.args[0][-1]["content"])
        assert retry.get("after_break") == request.get("after_break")
        history[-1]["text"] = reply["narration"]
        assert gm._read("pier")["history"] == history
        act(gm, "wait 1m")
        assert "after_break" not in json.loads(
            app.llm.chat_json.call_args.args[0][-1]["content"]
        )
