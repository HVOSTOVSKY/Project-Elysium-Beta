"""Installed GameSmith overlay permissions, deferred responses and restart."""

import urllib.error
from contextlib import closing

import pytest
from test_workstation_port import prepare, query

from ely.app import App
from ely.core.llm import Reply
from ely.workstation import backend
from gamesmith import runners

HINT = "/api/gamesmith/hint"
ASK = {"game": "Meadow", "question": "Find the key?", "level": 2, "where": "Tower"}


def test_installed_hint_has_no_panel_access(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web")
    with closing(App(cfg)) as app, backend(app) as env:
        web = app.registry.channels["local_web"]
        grant = web.game_environment()
        assert grant["GAMESMITH_ELYSIUM_PORT"] == env["ELY_WORKSTATION_PORT"]
        base = "http://127.0.0.1:" + env["ELY_WORKSTATION_PORT"]
        key = grant["GAMESMITH_HINT_KEY"]
        assert key and key != env["ELY_WORKSTATION_KEY"]
        auth = {"X-GameSmith-Hint": key}
        calls = []
        monkeypatch.setattr(app.llm, "health", lambda: (True, "ok"))

        def chat(messages, **kwargs):
            calls.append((messages, kwargs))
            return Reply(content="Look under the clock.")

        monkeypatch.setattr(app.llm, "chat", chat)
        for path, headers, data in [
            (HINT, {}, ASK),
            (HINT, {"X-GameSmith-Hint": "wrong"}, ASK),
            (HINT, {**auth, "Origin": "https://example.com"}, ASK),
            ("/api/control", auth, {"action": "model_game_release"}),
            ("/api/chat", auth, {"text": "ping"}),
            ("/api/dashboard/snapshot", auth, None),
        ]:
            with pytest.raises(urllib.error.HTTPError) as err:
                query(base, path, headers, data)
            assert err.value.code == 403
        assert not calls
        for level in [True, 0, 4]:
            with pytest.raises(urllib.error.HTTPError) as err:
                query(base, HINT, auth, dict(ASK, level=level))
            assert err.value.code == 400
        assert not calls
        assert query(base, HINT, auth, ASK) == {
            "text": "Look under the clock.",
            "queued": False,
        }
        assert len(calls) == 1 and not calls[0][1].get("tools")
        assert "Tower" in calls[0][0][1]["content"]
        web.role = "guest"
        assert not web.game_environment()
        with pytest.raises(urllib.error.HTTPError) as err:
            query(base, HINT, auth, ASK)
        assert err.value.code == 403
        assert len(calls) == 1


def test_deferred_hint_recovers_without_running_a_chat(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web")
    with closing(App(cfg)) as app, backend(app) as env:
        web = app.registry.channels["local_web"]
        grant = web.game_environment()
        base = "http://127.0.0.1:" + env["ELY_WORKSTATION_PORT"]
        auth = {"X-GameSmith-Hint": grant["GAMESMITH_HINT_KEY"]}
        assert query(base, HINT, auth, ASK)["queued"]
    with closing(App(cfg)) as app, backend(app) as env:
        web = app.registry.channels["local_web"]
        assert (
            web.game_environment()["GAMESMITH_HINT_KEY"] != grant["GAMESMITH_HINT_KEY"]
        )
        monkeypatch.setattr(app.llm, "health", lambda: (True, "ok"))
        monkeypatch.setattr(
            app.llm, "chat", lambda *a, **kw: Reply(content="By the clock.")
        )
        monkeypatch.setattr(web, "initiate", lambda *_: pytest.fail("Privileged chat"))
        web.overlay_hints.flush()
        web.overlay_hints.flush()
        events, _ = web.feed.since(0)
        assert sum("By the clock" in item.get("text", "") for item in events) == 1


def test_game_environment_is_restricted_to_opted_in_rpg(tmp_path, monkeypatch):
    grant = {
        "GAMESMITH_HINT_KEY": "private",
        "GAMESMITH_ELYSIUM_PORT": "50000",
        "GAMESMITH_HINT_LOCALE": "ja",
    }
    game = {"root": str(tmp_path), "engine": "rpgmaker-mv", "overlay": True}
    received = []
    monkeypatch.setattr(
        runners.subprocess, "Popen", lambda *a, **kw: received.append(kw["env"])
    )
    for item in (
        game,
        dict(game, online=True),
        dict(game, overlay=False),
        dict(game, engine="unity"),
    ):
        env = dict(
            grant,
            ELY_WORKSTATION_KEY="key",
            ELY_TELEGRAM_TOKEN="private",
            GAMESMITH_RELEASE_KEY="other",
            OPENAI_API_KEY="private",
            PATH="/usr/bin",
        )
        runners.start_command(item, ["game"], env, tmp_path / "game.log")
    assert received[0] == dict(grant, PATH="/usr/bin")
    assert all(e == {"PATH": "/usr/bin"} for e in received[1:])


def test_launcher_receives_bound_port_and_limited_keys(tmp_path, monkeypatch):
    import subprocess
    from types import SimpleNamespace

    from ely import dependencies
    from modules.integrations.desktop import gamesmith as native

    monkeypatch.delenv("ELY_GAMESMITH_ROOT", raising=False)
    monkeypatch.setattr(dependencies, "steam", lambda root: tmp_path)
    monkeypatch.setattr(dependencies, "compatibility", lambda root: True)
    cfg = prepare(tmp_path, monkeypatch, "local_web gamesmith")
    (tmp_path / "run.py").touch()
    with closing(App(cfg)) as app, backend(app) as env:
        web = app.registry.channels["local_web"]
        children = []

        def child(*args, **kw):
            children.append(kw.get("env", {}))
            return SimpleNamespace(wait=lambda **kw: 0, returncode=0, stdout="{}")

        with monkeypatch.context() as m:
            m.setenv("ELY_WORKSTATION_KEY", env["ELY_WORKSTATION_KEY"])
            m.setattr(subprocess, "Popen", child)
            m.setattr(subprocess, "run", child)
            m.setattr(native, "_child_command", lambda *args: (args, tmp_path))
            app.registry.plugins["gamesmith"].instance.open_launcher("")
            assert (
                children[0].get("GAMESMITH_ELYSIUM_PORT") == env["ELY_WORKSTATION_PORT"]
            )
            native.open_launcher("", tmp_path, 0, bridge=web.game_environment())
            native.play_game("test", tmp_path, 0, bridge=web.game_environment())
        assert len(children) == 3
        for values in children:
            assert "ELY_WORKSTATION_KEY" not in values
            assert web.game_environment().items() <= values.items()
        auth = {"X-GameSmith-Release": web.game_environment()["GAMESMITH_RELEASE_KEY"]}
        base = "http://127.0.0.1:" + env["ELY_WORKSTATION_PORT"]
        monkeypatch.setattr(web, "control", lambda data: {"ok": True})
        assert query(base, "/api/control", auth, {"action": "model_game_release"}) == {
            "ok": True
        }
        with pytest.raises(urllib.error.HTTPError) as err:
            query(base, "/api/control", auth, {"action": "model_start"})
        assert err.value.code == 403


def test_game_does_not_receive_internal_error(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web")
    with closing(App(cfg)) as app, backend(app) as env:
        grant = app.registry.channels["local_web"].game_environment()
        auth = {"X-GameSmith-Hint": grant["GAMESMITH_HINT_KEY"]}
        base = "http://127.0.0.1:" + env["ELY_WORKSTATION_PORT"]

        def fail():
            raise ValueError("private model settings")

        monkeypatch.setattr(app.llm, "health", fail)
        with pytest.raises(urllib.error.HTTPError) as err:
            query(base, HINT, auth, ASK)
        assert b"private" not in err.value.read()


def test_desktop_without_panel_uses_configured_port(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from modules.integrations.desktop import gamesmith
    from modules.integrations.desktop.plugin import DesktopPlugin

    plugin = DesktopPlugin()
    plugin.enabled = True
    plugin.ctx = SimpleNamespace(
        cfg=SimpleNamespace(webui={"port": 18771}, paths=SimpleNamespace(home=tmp_path))
    )
    monkeypatch.setattr(gamesmith, "open_launcher", lambda *args: args)
    assert plugin.gamesmith("open", "Sandbox") == ("Sandbox", tmp_path, 18771)


@pytest.mark.parametrize(
    "locale,word", [("en", "saved"), ("ru", "сохран"), ("ja", "保存"), ("zh", "已保存")]
)
def test_installed_overlay_retry_and_launcher_language(
    tmp_path, monkeypatch, locale, word
):
    from ely.core.heavy import heavy_job
    from ely.workstation import game_launcher_env

    cfg = prepare(tmp_path, monkeypatch, "local_web")
    cfg.locale = locale
    with closing(App(cfg)) as app, backend(app) as env:
        web = app.registry.channels["local_web"]
        grant = web.game_environment()
        assert (
            game_launcher_env(tmp_path, bridge=grant)["GAMESMITH_HINT_LOCALE"] == locale
        )
        base = "http://127.0.0.1:" + env["ELY_WORKSTATION_PORT"]
        auth = {"X-GameSmith-Hint": grant["GAMESMITH_HINT_KEY"]}
        monkeypatch.setattr(app.llm, "health", lambda: (True, "ok"))
        calls = []

        def chat(messages, **kw):
            calls.append(messages)
            return Reply(content="Look below the lamp.")

        monkeypatch.setattr(app.llm, "chat", chat)
        with heavy_job(tmp_path, "GameSmith"):
            saved = query(base, HINT, auth, ASK)
            assert saved["queued"] and word in saved["text"].lower()
            assert query(base, HINT, auth, ASK) == saved and not calls
        assert len(web.overlay_hints.pending()) == 1
        assert query(base, HINT, auth, ASK) == {
            "text": "Look below the lamp.",
            "queued": False,
        }
        web.overlay_hints.flush()
        assert len(calls) == 1 and not web.overlay_hints.pending()
        assert all("lamp" not in item.get("text", "") for item in web.feed.since(0)[0])


def test_panel_hint_acknowledges_after_completion(tmp_path, monkeypatch):
    import threading

    from test_workstation_port import wait_for_web_reply

    from ely.core.heavy import heavy_job
    from modules.integrations.desktop import hints

    cfg = prepare(tmp_path, monkeypatch, "local_web desktop")
    cfg.locale = "ja"
    with closing(App(cfg)) as app, backend(app) as env:
        web = app.registry.channels["local_web"]
        desktop = app.registry.plugins["desktop"].instance
        base = "http://127.0.0.1:" + env["ELY_WORKSTATION_PORT"]
        headers = {"Origin": base, "X-Elysium-Key": env["ELY_WORKSTATION_KEY"]}
        with heavy_job(tmp_path, "GameSmith"):
            saved = query(base, HINT, headers, ASK)
        assert saved["queued"] and "保存" in saved["text"]
        assert not web.overlay_hints.pending()
        monkeypatch.setattr(
            desktop, "_models", lambda: type("Models", (), {"alive": lambda _: True})()
        )
        started = threading.Event()
        release = threading.Event()
        calls = []

        def chat(text, job, files):
            calls.append((text, job["initiative"]))
            started.set()
            assert release.wait(6)
            return {"text": "時計の下です。", "stopped": ""}

        monkeypatch.setattr(web, "chat", chat)
        try:
            desktop._deliver_hints(tmp_path)
            assert started.wait(5)
            job = next(iter(web._jobs))
            assert len(hints.pending(tmp_path)) == 1
            with heavy_job(tmp_path, "GameSmith"):
                assert query(base, HINT, headers, dict(ASK, question="Bridge?"))[
                    "queued"
                ]
        finally:
            release.set()
        assert wait_for_web_reply(web, job)["text"] == "時計の下です。"
        assert "Japanese" in calls[0][0] and calls[0][1]
        assert [r["question"] for r in hints.pending(tmp_path)] == ["Bridge?"]
