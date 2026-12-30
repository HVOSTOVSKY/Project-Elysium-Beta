"""Drive a native snapshot build against real campaign storage on a disposable profile."""

import base64
import json
import os
import subprocess
import time
from contextlib import closing

import pytest
from test_workstation_port import prepare

from ely.app import App
from ely.workstation import backend


def encoded(value):
    return base64.b64encode(value.encode()).decode()


def expect(key, draft=""):
    return f"game-is:{encoded(key)}:{encoded(draft)}"


def field(text):
    return ["p:down:250:770", "p:up:250:770", "key:" + text]


@pytest.mark.skipif(not os.environ.get("ELY_TEST_GM_DESKTOP"), reason="optional native window test")
def test_move_ack(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web")
    with closing(App(cfg)) as app, backend(app) as env:
        web = app.registry.plugins["local_web"].instance
        gm = web._gm()
        for key in ("port", "pier"):
            gm.gm_create(key, "Bay", "Find the key", "Iris", title=key)
            gm.panel_action(key, 0, "hero_add", {"name": "Kai"})
        original = web.game_say
        card = web.game_state
        requests = []
        delayed = []

        def delayed_card(key, hero="", *args, **kwargs):
            # Exercise a real sheet load longer than the snapshot driver's 400 ms step.
            if key == "port" and not hero and len(requests) == 1:
                delayed.append(key)
                time.sleep(0.75)
            return card(key, hero, *args, **kwargs)

        def competing_turn(data):
            requests.append(dict(data))
            if len(requests) == 1:
                original({**data, "hero": "Iris", "text": "wait 2h"})
            result = original(data)
            time.sleep(1.8)
            return result

        monkeypatch.setattr(web, "game_state", delayed_card)
        monkeypatch.setattr(web, "game_say", competing_turn)
        port, pier = ["game-pick:" + encoded(k) for k in ("port", "pier")]
        # Hero selection is disabled until the party's default sheet has loaded.
        choose_kai = [port, expect("port"), "game-hero:" + encoded("Kai")]
        script = [
            "page:2", *choose_kai, expect("port"), *field("wait 1h"), expect("port", "wait 1h"),
            "key:Return", expect("port", "wait 1h"), pier, expect("pier"),
            *field("B"), *choose_kai, expect("port", "wait 1h"),
            "p:down:250:770", "p:up:250:770", "key:Return", "key:Return", pier, expect("pier", "B"),
            expect("pier", "B"), expect("pier", "B"), expect("pier", "B"),
            *choose_kai, expect("port"), pier, expect("pier", "B"),
        ]
        shot = tmp_path / "result.png"
        subprocess.run(
            [os.environ["ELY_TEST_GM_DESKTOP"], "--snapshot", str(shot), "--page", "2",
             "--play", "1", "--at", str(4000 + 400 * len(script)), "--chat-do", ";".join(script)],
            env={**os.environ, **env}, timeout=65, check=True,
        )
        assert shot.stat().st_size > 50000
        assert delayed
        assert requests == [
            {"hero": "Kai", "party": "port", "text": "wait 1h", "revision": n}
            for n in [1, 2]
        ]
        state = json.loads(gm.actor_state("port", "Kai"))
        assert state["revision"] == 3
        assert [row["actor"] for row in state["history"][-2:]] == ["Iris", "Kai"]
        assert json.loads(gm.actor_state("pier", "Kai"))["revision"] == 1


@pytest.mark.skipif(not os.environ.get("ELY_TEST_GM_DESKTOP"), reason="optional native window test")
def test_slow_switch_keeps_drafts(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web")
    with closing(App(cfg)) as app, backend(app) as env:
        web = app.registry.plugins["local_web"].instance
        gm = web._gm()
        for key in ("port", "pier", "lobby"):
            gm.gm_create(key, "Bay", "Find the key", "Iris", title=key)
        # Home polls the most recent campaign independently of the selected sheet.
        parties = web.game_parties

        def home_in_lobby():
            result = parties()
            for row in result["parties"]:
                row["last"] = 1 if row["key"] == "lobby" else 0
            return result

        monkeypatch.setattr(web, "game_parties", home_in_lobby)
        (tmp_path / "game-selection.json").write_text(json.dumps("port"))
        original = web.game_state
        delayed = []
        posted = []
        extra_reads = []
        history = web.game_history

        def observed_history(*args, **kwargs):
            extra_reads.append(args)
            return history(*args, **kwargs)

        def delayed_state(key, *args, **kwargs):
            if key == "pier":
                delayed.append(key)
                time.sleep(0.95)
            return original(key, *args, **kwargs)

        monkeypatch.setattr(web, "game_state", delayed_state)
        monkeypatch.setattr(web, "game_history", observed_history)
        monkeypatch.setattr(web, "game_say", lambda data: posted.append(data) or {"error": "unexpected"})
        port, pier = ["game-pick:" + encoded(k) for k in ("port", "pier")]
        script = [
            "page:2", port, expect("port"), *field("A"), expect("port", "A"),
            pier, "key:Return", expect("pier"), *field("B"), expect("pier", "B"),
            port, expect("port", "A"), pier, expect("pier", "B"),
        ]
        shot = tmp_path / "switch.png"
        run = subprocess.run(
            [os.environ["ELY_TEST_GM_DESKTOP"], "--snapshot", str(shot), "--page", "2",
             "--play", "1", "--at", "14800", "--chat-do", ";".join(script)],
            env={**os.environ, **env}, timeout=45,
        )
        assert not posted
        assert run.returncode == 0
        assert shot.stat().st_size > 50000
        assert delayed.count("pier") >= 2
        assert set(extra_reads) == {("lobby", 0)}
        assert json.loads((tmp_path / "game-selection.json").read_text()) == "pier"


@pytest.mark.skipif(not os.environ.get("ELY_TEST_GM_DESKTOP"), reason="optional native window test")
def test_snapshot_cannot_pass_before_script_runs(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web")
    with closing(App(cfg)) as app, backend(app) as env:
        report = tmp_path / "report.json"
        run = subprocess.run(
            [os.environ["ELY_TEST_GM_DESKTOP"], "--snapshot", str(tmp_path / "early.png"),
             "--page", "2", "--at", "800", "--chat-do", "page:2", "--chat-report", str(report)],
            env={**os.environ, **env}, timeout=30,
        )
        status = json.loads(report.read_text())
        assert run.returncode == 1
        assert not status["ok"] and "deadline" in status["errors"][0]


@pytest.mark.skipif(not os.environ.get("ELY_TEST_GM_DESKTOP"), reason="optional native window test")
def test_unreadable_bookmark_keeps_other_campaigns_reachable(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web")
    with closing(App(cfg)) as app, backend(app) as env:
        web = app.registry.plugins["local_web"].instance
        gm = web._gm()
        for key in ("port", "pier"):
            gm.gm_create(key, "Bay", "Find the key", "Iris", title=key)
        saved = gm._read_snapshot("port")[0]
        with gm.db.transaction():
            gm.db.execute("UPDATE gm_campaign SET world='{' WHERE campaign='port'")
        bookmark = tmp_path / "game-selection.json"
        bookmark.write_text(json.dumps("port"))
        requests = []
        original = web.game_state

        def seen(key, *args, **kwargs):
            requests.append((key, json.loads(bookmark.read_text())))
            return original(key, *args, **kwargs)

        monkeypatch.setattr(web, "game_state", seen)
        script = [
            "page:2", expect(""),
            # Click the first available card in the window, without a direct game-pick.
            "p:down:745:235", "p:up:745:235", expect("pier"),
            *field("Draft"), expect("pier", "Draft"),
            "game-pick:" + encoded("port"), expect("pier", "Draft"),
        ]
        shot = tmp_path / "recovery.png"
        run = subprocess.run(
            [os.environ["ELY_TEST_GM_DESKTOP"], "--snapshot", str(shot), "--page", "2",
             "--play", "1", "--at", "9500", "--chat-do", ";".join(script)],
            env={**os.environ, **env}, timeout=45,
        )
        assert shot.stat().st_size > 18000
        assert ("port", "port") not in requests
        assert ("pier", "port") in requests
        assert ("port", "pier") not in requests
        assert run.returncode == 0
        assert json.loads(bookmark.read_text()) == "pier"
        assert gm.db.execute(
            "SELECT CAST(world AS BLOB) FROM gm_campaign WHERE campaign='port'"
        ).fetchone()[0] == b"{"
        assert gm._read("pier")["turn"] == 0
        with gm.db.transaction():
            gm.db.execute("UPDATE gm_campaign SET world=? WHERE campaign='port'", (saved,))
        restored = ["page:2", expect("pier"), "game-pick:" + encoded("port"), expect("port")]
        subprocess.run(
            [os.environ["ELY_TEST_GM_DESKTOP"], "--snapshot", str(shot), "--page", "2",
             "--play", "1", "--at", "6200", "--chat-do", ";".join(restored)],
            env={**os.environ, **env}, timeout=45, check=True,
        )
        assert json.loads(bookmark.read_text()) == "port"
        assert gm._read_snapshot("port")[0] == saved
