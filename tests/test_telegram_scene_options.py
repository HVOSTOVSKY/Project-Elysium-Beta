"""Play a suggested move through the actual Telegram queue and the shared web API."""

import json

import pytest
from test_telegram_topics import bot as bot

from ely.core.scope import reset_scope, set_scope


def begin(c, scope, monkeypatch):
    gm = c.app.registry.plugins["gm"].instance

    def generate(messages, schema, **kw):
        assert "choices" in schema["properties"]
        return {
            "narration": "A bell rings.",
            "choices": ["wait 15 min", "Look for a key"],
        }

    monkeypatch.setattr(c.app.llm, "chat_json", generate)
    token = set_scope(scope)
    try:
        gm.gm_create("crew", world="Station", hero="Jo")
        gm.gm_mode("crew", "narrated")
        result = json.loads(gm.gm_act("crew", "wait 15", 1))
        assert result["narration"] == "A bell rings."
        return result
    finally:
        reset_scope(token)


def test_private_actions_after_restart(bot, monkeypatch):
    with bot() as c:
        initial = begin(c, "telegram:72#t7", monkeypatch)
        c.send(room=72)
        msg = c.tap(next(k for k in c.buttons() if "Jo" in k), room=72)
        assert "A bell rings." in msg and "wait 15 min" not in msg
        cb = c.buttons()["wait 15 min"]
    with bot() as c:
        monkeypatch.setattr(
            c.app.llm, "chat_json", lambda *a, **k: {"narration": "The tide rises."}
        )
        assert c.t["stale"] in c.send(button=cb, user=73, room=73)
        assert c.t["stale"] in c.send(button=cb, room=72, thread=3)
        assert "The tide rises." in c.send(button=cb, room=72)
        assert "wait 15 min" not in c.buttons()
        assert c.t["stale"] in c.send(button=cb, room=72)
        token = set_scope("telegram:72#t7")
        try:
            state = json.loads(c.app.registry.plugins["gm"].instance.gm_state("crew"))
            assert state["revision"] == initial["revision"] + 1
            assert (
                state["simulation"]["minutes"] == initial["simulation"]["minutes"] + 15
            )
            assert state["history"][-1]["action"] == "wait 15 min"
        finally:
            reset_scope(token)


@pytest.mark.parametrize("bot", [" local_web miniapp"], indirect=True)
def test_options_cross_clients_and_cannot_be_commands(bot, monkeypatch):
    with bot() as c:
        begin(c, "telegram:72", monkeypatch)
        web = c.app.registry.plugins["local_web"].instance
        auth = {"user": {"id": 72}}
        state = web.telegram_g_state(auth, {"party": "crew"})
        info = web.telegram_g_history(auth, {"party": "crew"})
        assert (
            state["choices"]
            == info["messages"][-1]["choices"]
            == ["wait 15 min", "Look for a key"]
        )
        data = {
            "party": "crew",
            "hero": "Jo",
            "revision": 2,
            "action": "choice",
            "text": "wait 15 min",
        }
        for patch in [{"text": "finish victory"}, {"revision": 1}, {"hero": "Unknown"}]:
            with pytest.raises(ValueError):
                web.telegram_game_action(auth, {**data, **patch})
        monkeypatch.setattr(
            c.app.llm, "chat_json", lambda *a, **k: {"narration": "The tide rises."}
        )
        assert web.telegram_game_action(auth, data)["revision"] == 3
        with pytest.raises(ValueError):
            web.telegram_game_action(auth, data)
        assert not web.telegram_g_state(auth, {"party": "crew"}).get("choices")


def test_enable_narration_explicitly_and_review_long_action(bot, monkeypatch):
    with bot() as c:
        gm = c.app.registry.plugins["gm"].instance
        scope = set_scope("telegram:72#t7")
        calls = []
        option = (
            "wait 15 min"
            + " " * 35
            + "by the lighthouse, then ask the ferryman about the key"
        )

        def respond(messages, schema, **kw):
            calls.append(messages)
            if "verb" in schema["properties"]:
                return {"verb": "look", "argument": "-"}
            return {"narration": "The quay.", "choices": [option]}

        monkeypatch.setattr(c.app.llm, "chat_json", respond)
        try:
            gm.gm_create("crew", world="Quay", hero="Jo")
            c.send(room=72)
            c.tap(next(k for k in c.buttons() if "Jo" in k), room=72)
            assert c.t["narration_consent"] in c.tap(
                c.t["btn_enable_narration"], room=72
            )
            cancelled = c.buttons()[c.t["btn_confirm_narration"]]
            c.tap(c.t["btn_back"], room=72)
            assert c.t["stale"] in c.send(room=72, button=cancelled)
            c.send(room=72)
            c.tap(next(k for k in c.buttons() if "Jo" in k), room=72)
            c.tap(c.t["btn_enable_narration"], room=72)
            confirm = c.buttons()[c.t["btn_confirm_narration"]]
            assert json.loads(gm.gm_state("crew"))["revision"] == 0
            c.send(room=72, button=confirm)
            assert c.t["btn_disable_narration"] in c.buttons()
            assert not calls
            c.tap(c.t["btn_look"], room=72)
            assert len(calls) == 1
            review = next(k for k in c.buttons() if k.startswith("wait 15"))
            assert "ferryman" in c.tap(review, room=72)
            assert len(calls) == 1
            assert json.loads(gm.gm_state("crew"))["revision"] == 2
            c.tap(c.t["btn_choose"], room=72)
            state = json.loads(gm.gm_state("crew"))
            assert state["revision"] == 3
            c.tap(c.t["btn_disable_narration"], room=72)
            assert c.t["btn_enable_narration"] in c.buttons()
            assert c.t["stale"] in c.send(room=72, button=confirm)
        finally:
            reset_scope(scope)


@pytest.mark.parametrize("bot", [" local_web"], indirect=True)
def test_desktop_choice_respects_selected_hero_and_revision(bot, monkeypatch):
    with bot() as c:
        web = c.app.registry.plugins["local_web"].instance
        gm = c.app.registry.plugins["gm"].instance
        gm.gm_create("ship", world="Ferry", hero="Jo")
        gm.gm_hero("ship", "friend", "Ira", "Pilot", 11)
        gm.gm_mode("ship", "narrated")
        monkeypatch.setattr(
            c.app.llm,
            "chat_json",
            lambda *a, **k: {"narration": "Fog.", "choices": ["wait 15 min"]},
        )
        gm.gm_act("ship", "look", 2)
        history = web.game_history("ship")
        choice = history["messages"][-1]["choices"][0]
        data = {
            "text": choice,
            "party": "ship",
            "hero": "Ira",
            "revision": history["last_id"],
        }
        result = web.game_say(data)
        assert result["history"][-1]["actor"] == "Ira"
        assert result["revision"] == 4
        with pytest.raises(ValueError):
            web.game_say(data)


def test_forum_member_can_play_but_only_owner_controls_narration(bot, monkeypatch):
    with bot() as c:
        initial = begin(c, f"forum:{c.transport.key}/forum/-1007/1", monkeypatch)
        c.send()
        c.tap(next(k for k in c.buttons() if "Jo" in k))
        owner = c.buttons()[c.t["btn_disable_narration"]]
        assert c.t["stale"] in c.send(button=owner, user=73)
        c.send(user=73)
        c.tap(next(k for k in c.buttons() if "Jo" in k), user=73)
        assert c.t["btn_disable_narration"] not in c.buttons()
        assert "A bell rings." in c.tap("wait 15 min", user=73)
        assert c.t["stale"] in c.send(button=owner)
        token = set_scope(f"forum:{c.transport.key}/forum/-1007/1")
        try:
            state = json.loads(c.app.registry.plugins["gm"].instance.gm_state("crew"))
            assert state["play_mode"] == "narrated"
            assert state["revision"] == initial["revision"] + 1
            assert state["history"][-1]["action"] == "wait 15 min"
        finally:
            reset_scope(token)


def test_retry_scene_after_restart_is_scoped_and_does_not_buy_twice(bot, monkeypatch):
    with bot() as c:
        gm = c.app.registry.plugins["gm"].instance
        token = set_scope("telegram:72#t7")
        try:
            gm.gm_create("crew", world="Station", hero="Jo")
            gm.gm_mode("crew", "narrated")
            monkeypatch.setattr(c.app.llm, "chat_json", lambda *a, **k: None)
            initial = json.loads(gm.gm_act("crew", "buy", 1))
        finally:
            reset_scope(token)
        c.send(room=72)
        c.tap(next(k for k in c.buttons() if "Jo" in k), room=72)
        retry = c.buttons()[initial["scene_retry"]]
    with bot() as c:
        calls = []

        def success(*args, **kwargs):
            calls.append(True)
            return {"narration": "A shop bell rings.", "choices": ["Ask the clerk"]}

        monkeypatch.setattr(c.app.llm, "chat_json", success)
        assert c.t["stale"] in c.send(button=retry, user=73, room=73)
        assert c.t["stale"] in c.send(button=retry, room=72, thread=3)
        assert not calls
        assert "A shop bell rings." in c.send(button=retry, room=72)
        assert "Ask the clerk" in c.buttons()
        assert initial["scene_retry"] not in c.buttons()
        assert c.t["stale"] in c.send(button=retry, room=72)
        assert calls == [True]
        token = set_scope("telegram:72#t7")
        try:
            gm = c.app.registry.plugins["gm"].instance
            current = json.loads(gm.gm_state("crew"))
            for key in ("bag", "coins", "revision", "hour", "minute"):
                assert current[key] == initial[key]
        finally:
            reset_scope(token)


@pytest.mark.parametrize("bot", [" local_web miniapp"], indirect=True)
def test_retry_scene_from_private_miniapp_uses_correct_world(bot, monkeypatch):
    with bot() as c:
        gm = c.app.registry.plugins["gm"].instance
        web = c.app.registry.plugins["local_web"].instance
        token = set_scope("telegram:72")
        try:
            gm.gm_create("crew", world="Station", hero="Jo")
            gm.gm_mode("crew", "narrated")
            monkeypatch.setattr(c.app.llm, "chat_json", lambda *a, **k: None)
            initial = json.loads(gm.gm_act("crew", "wait 1", 1))
        finally:
            reset_scope(token)
        monkeypatch.setattr(
            c.app.llm, "chat_json", lambda *a, **k: {"narration": "It starts to rain."}
        )
        data = {"party": "crew", "revision": 2, "action": "retry_narration"}
        auth = {"user": {"id": 72}}
        with pytest.raises(ValueError):
            web.telegram_game_action({"user": {"id": 73}}, data)
        assert web.telegram_g_state(auth, data)["scene_retry"]
        result = web.telegram_game_action(auth, data)
        assert result["narration"] == "It starts to rain."
        assert initial["simulation"]["minutes"] == result["simulation"]["minutes"]
        with pytest.raises(ValueError):
            web.telegram_game_action(auth, data)
