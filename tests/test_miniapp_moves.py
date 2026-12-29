"""Set ELY_TEST_MINIAPP_BROWSER=1 with Node and Playwright Chromium installed."""

import json
import os
import subprocess
import threading
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_workstation_port import auth, prepare

from ely.app import App
from ely.core.scope import reset_scope, set_scope
from ely.i18n import pack
from ely.workstation import backend


@pytest.mark.skipif(
    os.environ.get("ELY_TEST_MINIAPP_BROWSER") != "1", reason="optional Chromium test"
)
@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_move_form(tmp_path, monkeypatch, lang):
    cfg = prepare(tmp_path, monkeypatch, "gm telegram local_web miniapp")
    cfg.locale = lang
    with closing(App(cfg)) as app, backend(app):
        gm = app.registry.plugins["gm"].instance
        token = set_scope("telegram:73")
        try:
            for key in ("port", "pier"):
                gm.gm_create(key, "Bay", "Find the key", "Iris", title=key)
                gm.panel_action(key, 0, "hero_add", {"name": "Kai"})
                assert json.loads(gm.actor_state(key, "Kai"))["revision"] == 1
            gm.gm_create("quay", "Bay", "Find the key", "Iris", title="quay")
            gm.gm_act("quay", "look", 0)
            gm.gm_create("ferry", "Bay", "Pilot", "Iris", title="ferry")
            gm.gm_mode("ferry", "narrated")
            monkeypatch.setattr(gm.ctx, "llm", None)
            paused = json.loads(gm.gm_act("ferry", "wait 1", 1))
            assert paused["narration_error"] == "offline"
            assert json.loads(gm.gm_state("ferry"))["scene_retry"]
            monkeypatch.setattr(
                gm.ctx, "llm", SimpleNamespace(chat_json=lambda *a, **kw: {"narration": "All aboard."})
            )
            with gm.db.transaction("test.choice"):
                world = gm._read("quay")
                world.update(narration="The ferry is here.", choices=["wait 1h", "look"])
                gm.db.execute(
                    "UPDATE gm_campaign SET world=? WHERE scope=? AND campaign=?",
                    (json.dumps(world), "telegram:73", "quay"),
                )
            with app.registry.services["miniapp"].make(0) as server:
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    labels = pack(lang)
                    config = {
                        "url": f"http://127.0.0.1:{server.server_port}/telegram",
                        "init": auth(73)["X-Telegram-Init-Data"],
                        "lang": lang,
                        "game": labels["mini"]["game"],
                        "opening": labels["mini"]["opening"],
                        "reconnect": labels["mini"]["reconnect"],
                        "labels": labels["mini_game"]["labels"],
                    }
                    subprocess.run(
                        ["node", str(Path(__file__).with_name("miniapp_moves.cjs"))],
                        input=json.dumps(config),
                        text=True,
                        timeout=70,
                        check=True,
                    )
                finally:
                    server.shutdown()
                    thread.join(5)
            port = json.loads(gm.actor_state("port", "Kai"))
            assert port["revision"] == 2 and port["history"][-1]["actor"] == "Kai"
            pier = json.loads(gm.actor_state("pier", "Kai"))
            assert pier["revision"] == 5
            assert [entry["actor"] for entry in pier["history"][-4:]] == ["Kai"] * 4
            quay = json.loads(gm.actor_state("quay", "Iris"))
            assert quay["revision"] == 7
            assert [move["action"] for move in quay["history"][-5:]] == [
                "wait 1h", "wait 2h", "wait 1h", "wait 3h", "wait 4h"
            ]
            ferry = json.loads(gm.actor_state("ferry", "Iris"))
            assert ferry["revision"] == 2 and ferry["narrations"] == 1
        finally:
            reset_scope(token)


def test_competing_clients_confirm_only_the_winning_turn(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from urllib.error import HTTPError

    from test_workstation_port import query

    cfg = prepare(tmp_path, monkeypatch, "gm telegram local_web miniapp")
    cfg.telegram.admin_chats = ["72"]
    with (
        closing(App(cfg)) as app,
        backend(app) as env,
        app.registry.services["miniapp"].make(0) as server,
    ):
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            mobile = f"http://127.0.0.1:{server.server_port}/telegram/api/"
            desktop = "http://127.0.0.1:" + env["ELY_WORKSTATION_PORT"]
            headers = {"Origin": desktop, "X-Elysium-Key": env["ELY_WORKSTATION_KEY"]}
            for uid in (72, 73):
                query(
                    mobile,
                    "g_start",
                    auth(uid),
                    {
                        "campaign": "port",
                        "title": "Port",
                        "hero": "Iris",
                        "world": "Bay",
                        "story": "Pilot",
                    },
                )
            (local_key,) = query(desktop, "/api/game/parties", headers)["parties"]
            state = query(mobile, "game?party=port", auth(72))
            barrier = threading.Barrier(2, timeout=8)
            ids = ("a" * 32, "b" * 32)

            def submit(client):
                body = {
                    "party": "port",
                    "text": "wait 1h",
                    "hero": "Iris",
                    "move_id": ids[client],
                    "revision": 0,
                    "created": state["created_at"],
                }
                barrier.wait()
                try:
                    if client:
                        return query(
                            mobile, "game_action", auth(72), {**body, "action": "say"}
                        )["revision"]
                    return query(
                        desktop,
                        "/api/game/say",
                        headers,
                        {**body, "party": local_key["key"]},
                    )["revision"]
                except HTTPError as error:
                    assert error.code == 400
                    assert json.load(error)["error"] == "stale"
                    return 0

            with ThreadPoolExecutor(2) as pool:
                results = list(pool.map(submit, (0, 1)))
            assert sorted(results) == [0, 1]
            for client, move_id in enumerate(ids):
                path = "game?party=port&receipt=" + move_id
                result = query(mobile, path, auth(72))
                assert (
                    result["revision"] == 1
                    and result.get("move_revision", 0) == results[client]
                )
                guest = query(mobile, path, auth(73))
                assert guest["revision"] == 0 and "move_revision" not in guest
        finally:
            server.shutdown()
            worker.join(5)
