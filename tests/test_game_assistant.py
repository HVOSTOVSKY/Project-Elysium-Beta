"""Explicit campaign selection, reversible proposals and read-only questions."""

import json
from contextlib import closing
from unittest.mock import Mock

import pytest
from test_workstation_port import prepare

from ely.app import App
from ely.core.llm import Reply, ToolCall
from ely.core.scope import reset_scope, set_scope

OWNER = {"user": {"id": 72}}
OTHER = {"user": {"id": 73}}


def pair(app):
    gm = app.registry.plugins["gm"].instance
    for scope in ("telegram:72", "telegram:73", "default"):
        token = set_scope(scope)
        try:
            for key in ("pier", "garden"):
                gm.gm_create(key, "Port", "Find the key", "Iris")
                gm.panel_action(key, 0, "hero_add", {"name": "Kai"})
        finally:
            reset_scope(token)
    return app.registry.channels["local_web"]


def request(state, action, **data):
    return dict(
        action=action,
        party=state["party"],
        hero=state["hero"]["name"],
        revision=state["revision"],
        stamp=state["assistant"]["stamp"],
        **data,
    )


def choice(app, operation, **args):
    app.llm.chat = Mock(
        return_value=Reply(
            tool_calls=[ToolCall("fixture", operation, args)], finish="tool_calls"
        )
    )


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_panel_confirmation_is_bound_to_hero_campaign_and_profile(
    tmp_path, monkeypatch, lang
):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web telegram miniapp")
    cfg.locale = lang
    with closing(App(cfg)) as app:
        web = pair(app)
        start = web.telegram_game(OWNER, "pier", "Kai")
        choice(app, "gm_item", what="Pass")
        response = web.telegram_game_action(
            OWNER, request(start, "table_propose", text="Give me a pass")
        )
        pending = response["pending"]
        assert (
            "Pass" in pending["summary"]
            and "Kai" in pending["summary"]
            and "/gm" not in pending["summary"]
        )
        frames = app.llm.chat.call_args.args[0]
        assert json.loads(frames[1]["content"])["table"]["selected_hero"] == "Kai"
        assert len(app.llm.chat.call_args.kwargs["tools"]) == 42
        assert "Pass" not in web.telegram_game(OWNER, "pier", "Kai")["bag"]
        assert "pending" not in web.telegram_game(OWNER, "pier", "Iris")["assistant"]
        wrong = request(
            web.telegram_game(OWNER, "pier", "Iris"),
            "table_accept",
            token=pending["token"],
        )
        with pytest.raises(ValueError):
            web.telegram_game_action(OWNER, wrong)
        accept = request(start, "table_accept", token=pending["token"])
        for other in [
            web.telegram_game(OTHER, "pier", "Kai"),
            web.telegram_game(OWNER, "garden", "Kai"),
            web.game_state("pier", "Kai"),
        ]:
            assert "pending" not in other["assistant"]
        for invalid in (
            {"party": "garden"},
            {"revision": False},
            {"hero": ""},
            {"stamp": "old"},
            {"token": "old"},
        ):
            with pytest.raises(ValueError):
                web.telegram_game_action(OWNER, accept | invalid)
        with pytest.raises(ValueError):
            web.telegram_game_action(OTHER, accept)
    with closing(App(cfg)) as app:
        web = app.registry.channels["local_web"]
        current = web.telegram_game(OWNER, "pier", "Kai")
        assert current["assistant"]["pending"] == pending
        web.telegram_game_action(OWNER, accept)
        assert web.telegram_game(OWNER, "pier", "Kai")["bag"]["Pass"] == 1
        assert "Pass" not in web.telegram_game(OWNER, "pier", "Iris")["bag"]
        with pytest.raises(ValueError):
            web.telegram_game_action(OWNER, accept)


def test_turn_free_questions_and_reads(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web telegram miniapp")
    with closing(App(cfg)) as app:
        web = pair(app)
        state = web.game_state("pier", "Kai")
        before = web._gm()._read("pier")
        answer = "В гавани тихо."
        app.llm.chat = Mock(return_value=Reply(content=answer, finish="stop"))
        app.llm.count = lambda text: len(text) // 3
        assert (
            web.game_act(request(state, "table_ask", text="Что я вижу?"))["result"]
            == answer
        )
        assert not app.llm.chat.call_args.kwargs.get("tools")
        prompt = next(
            frame["content"]
            for frame in app.llm.chat.call_args.args[0]
            if "Current game state and dialogue follow." in frame["content"]
        )
        snapshot = json.JSONDecoder().raw_decode(
            prompt.split("Current game state and dialogue follow.\n", 1)[1]
        )[0]
        assert snapshot["state"]["selected_hero"] == "Kai"
        choice(app, "gm_sheet_show")
        result = web.game_act(request(state, "table_propose", text="Show my hero"))
        assert "Kai" in result["result"] and not result.get("pending")
        assert web._gm()._read("pier") == before


def test_pending_actions_are_independent_and_one_use(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web telegram miniapp")
    with closing(App(cfg)) as app:
        web = pair(app)

        def draft(hero, item):
            state = web.game_state("pier", hero)
            choice(app, "gm_item", what=item, who="Iris")
            pending = web.game_act(
                request(state, "table_propose", text="Give Iris " + item)
            )["pending"]
            return request(state, "table_accept", token=pending["token"])

        a = draft("Iris", "Map")
        b = draft("Kai", "Lamp")
        web.game_act(a | {"action": "table_cancel"})
        with pytest.raises(ValueError):
            web.game_act(a)
        web.game_act(b)
        assert "Map" not in web.game_state("pier", "Iris")["bag"]
        assert web.game_state("pier", "Iris")["bag"]["Lamp"] == 1


def test_party_read_and_rename_follow_the_selected_hero(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web telegram miniapp")
    with closing(App(cfg)) as app:
        web = pair(app)
        web._gm().gm_hero("pier", "Pilot", "Mira")
        state = web.game_state("pier", "Mira")
        choice(app, "gm_party")
        read = web.game_act(request(state, "table_propose", text="What are my stats?"))
        assert read["result"].startswith("Mira ·")
        choice(app, "gm_hero", player="Pilot", name="Rose")
        review = web.game_act(request(state, "table_propose", text="Rename me Rose"))[
            "pending"
        ]
        assert "Mira → Rose" in review["summary"]
        after = web.game_act(request(state, "table_accept", token=review["token"]))
        assert after["selected"] == "Rose"
        assert web.game_state("pier", after["selected"])["hero"]["name"] == "Rose"


def test_turn_change_during_proposal_and_stale_confirm(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web telegram miniapp")
    with closing(App(cfg)) as app:
        web = pair(app)
        before = web.game_state("pier", "Kai")

        def play(*args, **kwargs):
            web._gm().gm_item("pier", "Map", "Kai")
            return Reply(
                tool_calls=[ToolCall("test", "gm_item", {"what": "Key"})],
                finish="tool_calls",
            )

        app.llm.chat = play
        with pytest.raises(ValueError):
            web.game_act(request(before, "table_propose", text="Give me a key"))
        second = web.game_state("pier", "Kai")
        assert "pending" not in second["assistant"]
        choice(app, "gm_item", what="Compass")
        pending = web.game_act(
            request(second, "table_propose", text="Give me a compass")
        )["pending"]
        web._gm().gm_item("pier", "Hat", "Kai")
        after = web.game_state("pier", "Kai")
        assert "pending" not in after["assistant"]
        for state in (after, second):
            with pytest.raises(ValueError):
                web.game_act(request(state, "table_accept", token=pending["token"]))
        assert "Compass" not in web.game_state("pier", "Kai")["bag"]


def test_owner_can_confirm_miniapp_request_over_desktop_http(tmp_path, monkeypatch):
    from test_workstation_port import query

    from ely.kernel.config import Config
    from ely.workstation import backend

    prepare(tmp_path, monkeypatch, "gm local_web telegram miniapp")
    path = tmp_path / "ely.toml"
    with path.open("a") as stream:
        stream.write('admin_chats=["72"]\n')
    with closing(App(Config.load(path))) as app, backend(app) as env:
        web = pair(app)
        base = "http://127.0.0.1:" + env["ELY_WORKSTATION_PORT"]
        headers = {"Origin": base, "X-Elysium-Key": env["ELY_WORKSTATION_KEY"]}
        start = web.telegram_game(OWNER, "pier", "Kai")
        choice(app, "gm_item", what="Compass")
        result = web.telegram_game_action(
            OWNER, request(start, "table_propose", text="Give me a compass")
        )
        refs = [
            p["key"]
            for p in query(base, "/api/game/parties", headers)["parties"]
            if p["key"].startswith("tg-")
        ]
        assert len(refs) == 2
        ref = next(
            key
            for key in refs
            if "pending"
            in query(base, "/api/game/state?party=" + key + "&hero=Kai", headers)[
                "assistant"
            ]
        )
        current = query(base, "/api/game/state?party=" + ref + "&hero=Kai", headers)
        assert current["assistant"]["pending"] == result["pending"]
        cmd = request(current, "table_accept", token=result["pending"]["token"])
        applied = query(base, "/api/game/act", headers, cmd)
        assert "Compass" in applied["result"]
        assert web.telegram_game(OWNER, "pier", "Kai")["bag"]["Compass"] == 1
        assert "Compass" not in web.telegram_game(OTHER, "pier", "Kai")["bag"]
        assert "Compass" not in web.game_state("pier", "Kai")["bag"]


def test_long_story_keeps_the_selected_journal(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web telegram miniapp")
    with closing(App(cfg)) as app:
        web = pair(app)
        gm = web._gm()
        for turn, action in enumerate([
            "quest Beacon | Repair | Find the lamp; Climb",
            "quest поручить Beacon | Kai",
            "conflict начать | Debate | Save the ferry | Council",
            "conflict шаг | успех",
            "faction Guild | Sailors | Rescue",
        ], 1):
            gm.gm_act("pier", action, turn)
        state = web.game_state("pier", "Kai")
        join = state["membership"]["groups"][0]["offers"]["join"]["command"]
        gm._resolve_turn("pier", join, state["revision"], hero="Kai", narrate=False)
        world = gm._read("pier")
        world["history"].extend(
            dict(world["history"][-1], text="story " * 500) for _ in range(5)
        )
        gm.db.execute(
            "UPDATE gm_campaign SET world=? WHERE campaign='pier' AND scope='default'",
            (json.dumps(world),),
        )
        state = web.game_state("pier", "Kai")
        app.llm.count = lambda text: len(text) // 3
        app.llm.chat = Mock(return_value=Reply(content="Найти лампу.", finish="stop"))
        web.game_act(request(state, "table_ask", text="Что мне поручили?"))
        prompt = next(
            frame["content"]
            for frame in app.llm.chat.call_args.args[0]
            if "Current game state and dialogue follow." in frame["content"]
        )
        brief = json.JSONDecoder().raw_decode(
            prompt.split("Current game state and dialogue follow.\n", 1)[1]
        )[0]["state"]
        assert "history" not in brief
        assert brief["quests"][0]["step"] == "Find the lamp"
        assert brief["quests"][0]["assigned"] == "Kai"
        assert brief["memberships"]["Guild"]["rank"] == 0
        assert brief["conflict"]["прогресс"] > 0
        assert "история" not in brief["conflict"]
        choice(app, "gm_sheet_show")
        web.game_act(request(state, "table_propose", text="My sheet"))
        table = json.loads(app.llm.chat.call_args.args[0][1]["content"])["table"]
        for field in ("quests", "memberships", "conflict"):
            assert table[field] == brief[field]


def test_catalogue_item_cannot_replace_panel_revision(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web telegram miniapp")
    with closing(App(cfg)) as app:
        web = pair(app)
        web._gm().gm_thing("pier", name="revision", about="a journal")
        state = web.game_state("pier", "Kai")
        choice(app, "gm_things")
        answer = web.game_act(request(state, "table_propose", text="Show the catalogue"))
        assert "a journal" in answer["result"]
        assert answer["revision"] == state["revision"]
