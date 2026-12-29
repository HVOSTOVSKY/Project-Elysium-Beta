"""Launch the installed Mini App against local listeners and a recording bot."""

import signal
from contextlib import closing
from threading import Event
from types import SimpleNamespace

import pytest
from test_workstation_port import prepare

from ely.app import App
from ely.channels import Transport
from ely.run import launch


def run_local(app, monkeypatch, exercise):
    signals = {}
    errors = []

    def fake_signal(number, handler):
        return signals.setdefault(number, handler)

    def fake_worker(transport):
        try:
            exercise()
        except BaseException as exc:
            errors.append(exc)
        finally:
            signals[signal.SIGTERM]()

    monkeypatch.setattr(signal, "signal", fake_signal)
    monkeypatch.setattr(Transport, "run", fake_worker)
    assert launch(app, SimpleNamespace(channel=["miniapp", "telegram"])) == 0
    if errors:
        raise errors[0]


@pytest.mark.parametrize("owner_only", [True, False])
def test_configured_url_installs_private_buttons(tmp_path, monkeypatch, owner_only):
    cfg = prepare(tmp_path, monkeypatch, "telegram local_web miniapp")
    cfg.telegram.enabled = True
    cfg.telegram.owner_only = owner_only
    cfg.telegram.admin_chats = ["72"]
    cfg.telegram.webapp_url = "https://mini.example.org/"
    cfg.raw_sections["clients"] = {"miniapp_port": 0}
    sent = []
    done = Event()
    expected = [72] if owner_only else [72, 73]

    def record(method, **payload):
        sent.append((method, payload))
        if len(sent) == len(expected):
            done.set()
        return True

    with closing(App(cfg)) as app:
        channel = app.registry.channels["telegram"]
        monkeypatch.setattr(channel.bot, "call", record)

        def check():
            assert done.wait(3)
            assert channel.webapp_url() == "https://mini.example.org/telegram"

        run_local(app, monkeypatch, check)
        assert [item[1]["chat_id"] for item in sent] == expected
        for method, payload in sent:
            assert method == "setChatMenuButton"
            assert payload["menu_button"] == {
                "type": "web_app",
                "text": "Элиза",
                "web_app": {"url": "https://mini.example.org/telegram"},
            }


def test_unconfigured_miniapp_does_not_announce(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "telegram local_web miniapp")
    cfg.telegram.enabled = True
    cfg.raw_sections["clients"] = {"miniapp_port": 0}
    with closing(App(cfg)) as app:
        sent = []
        monkeypatch.setattr(
            app.registry.channels["telegram"].bot,
            "call",
            lambda *a, **kw: sent.append((a, kw)),
        )
        run_local(app, monkeypatch, lambda: None)
        assert not sent


def test_quick_tunnel_forwards_only_miniapp(tmp_path, monkeypatch):
    import shutil
    import subprocess
    import sys
    import urllib.request
    from urllib.error import HTTPError

    cfg = prepare(tmp_path, monkeypatch, "telegram local_web miniapp")
    cfg.telegram.enabled = True
    cfg.raw_sections["clients"] = {"miniapp_port": 0, "quick_tunnel": True}
    sent, processes = [], []
    ready, stop = Event(), Event()
    checking, online = Event(), Event()

    def probe(base):
        checking.set()
        return online.wait(3) and base == "https://first-77.trycloudflare.com"


    class Output:
        def __iter__(self):
            yield "link https://docs.example.org"
            yield "invalid https://test.trycloudflare.com.example.org"
            yield "| https://first-77.trycloudflare.com |"
            yield "| https://first-77.trycloudflare.com |"
            stop.wait(10)

        def close(self):
            pass

    class Process:
        def __init__(self, cmd, **kwargs):
            self.cmd = cmd
            self.stdout = Output()
            self.environment = kwargs["env"]
            processes.append(self)

        def wait(self, timeout=None):
            if not stop.wait(timeout or 10):
                raise subprocess.TimeoutExpired(self.cmd, timeout)
            return 0

        def poll(self):
            return 0 if stop.is_set() else None

        def terminate(self):
            stop.set()

        kill = terminate

    def record(method, **payload):
        sent.append((method, payload))
        if len(sent) == 2:
            ready.set()
        return True

    with closing(App(cfg)) as app:
        channel = app.registry.channels["telegram"]
        service = app.registry.services["miniapp"]
        monkeypatch.setattr(channel.bot, "call", record)
        module = sys.modules[type(service).__module__]
        monkeypatch.setattr(module.tunnel, "ready", probe)
        original = shutil.which
        monkeypatch.setattr(
            shutil,
            "which",
            lambda name: (
                "/fake/cloudflared" if name == "cloudflared" else original(name)
            ),
        )
        monkeypatch.setattr(subprocess, "Popen", Process)

        def check():
            assert checking.wait(3)
            assert not sent
            assert not channel.webapp_url()
            assert not service.health()[0]
            online.set()
            assert ready.wait(3)
            assert len(processes) == 1
            proc = processes[0]
            assert not any(k.startswith("ELY_") for k in proc.environment)
            target = proc.cmd[proc.cmd.index("--url") + 1]
            assert (
                target.startswith("http://127.0.0.1:") and target != service._upstream()
            )
            with urllib.request.urlopen(target + "/telegram", timeout=4) as response:
                assert response.status == 200
            with pytest.raises(HTTPError) as error:
                urllib.request.urlopen(target + "/api/control", timeout=4)
            assert error.value.code == 404
            assert channel.webapp_url() == "https://first-77.trycloudflare.com/telegram"

        run_local(app, monkeypatch, check)
        assert stop.is_set() and channel.webapp_url() == ""
        assert [p["menu_button"]["type"] for _, p in sent] == [
            "web_app",
            "web_app",
            "commands",
            "commands",
        ]


def test_tunnel_opt_in_and_fixed_origin_are_exclusive(monkeypatch):
    import tomllib

    import install
    from distribution import preflight

    base = [
        "--yes",
        "--model",
        "fixture",
        "--channels",
        "miniapp",
        "--telegram-users",
        "72",
    ]
    direct = install.options(base + ["--origin", "https://mini.example.org"])
    assert preflight.probe("https_origin", direct)
    assert not getattr(direct, "quick_tunnel", False)
    quick = install.options(base + ["--quick-tunnel"])
    monkeypatch.setattr(preflight.shutil, "which", lambda binary: None)
    assert not preflight.probe("https_origin", quick)
    monkeypatch.setattr(preflight.shutil, "which", lambda binary: "/fake/cloudflared")
    assert preflight.probe("https_origin", quick)
    data = tomllib.loads(
        preflight.config(quick, ["telegram", "miniapp", "miniapp_studio"])
    )
    assert data["clients"]["quick_tunnel"] is True
    assert not data["telegram"].get("webapp_url")
    with pytest.raises((SystemExit, ValueError)):
        install.options(
            base + ["--quick-tunnel", "--origin", "https://mini.example.org"]
        )


@pytest.mark.parametrize(
    "origin",
    ["https://bad..host", "https://host:", "https://bad;host", "https://-host.test"],
)
def test_malformed_origin(origin):
    from ely.connect import miniapp_url

    with pytest.raises(ValueError):
        miniapp_url(origin)


def test_removed_channel_does_not_enable_a_tunnel():
    import tomllib

    import install
    from distribution import preflight

    options = install.options(
        [
            "--yes",
            "--model",
            "fixture",
            "--channels",
            "miniapp",
            "--telegram-users",
            "72",
            "--quick-tunnel",
        ]
    )
    cfg = tomllib.loads(preflight.config(options, ["web"]))
    assert not cfg["clients"].get("quick_tunnel")


def test_replace_temporary_button_once_for_each_allowed_chat(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "telegram local_web miniapp")
    cfg.telegram.enabled = True
    sent = []
    with closing(App(cfg)) as app:
        channel = app.registry.channels["telegram"]
        service = app.registry.services["miniapp"]
        monkeypatch.setattr(channel.bot, "call", lambda method, **kw: sent.append(kw))
        service._quick = True
        for name in ("first", "next"):
            base = f"https://{name}.trycloudflare.com"
            service.on_url(base).join(3)
            assert service.on_url(base) is None
            assert channel.webapp_url() == base + "/telegram"
        service.on_url("")
        assert not channel.webapp_url()
        assert [s["chat_id"] for s in sent[:4]] == [72, 73, 72, 73]
        assert {s["chat_id"] for s in sent[4:] if s["menu_button"]["type"] == "commands"} == {72, 73}
        assert len(sent) == 6


def test_classic_listener_obeys_tunnel_selection(tmp_path, monkeypatch):
    import sys
    import urllib.request
    from urllib.error import HTTPError

    cfg = prepare(tmp_path, monkeypatch, "telegram local_web miniapp")
    cfg.telegram.enabled = True
    cfg.legacy_profile = True
    cfg.raw_sections["miniapp"] = {"port": 0}
    targets, buttons = [], []

    class Route:
        def __init__(self, server, announce):
            self.address = server.server_address
            self.announce = announce

        def start(self):
            targets.append(self.address)
            self.announce("https://demo.trycloudflare.com").join(3)

        def stop(self):
            self.announce("")

    with closing(App(cfg)) as app:
        service = app.registry.services["miniapp"]
        module = sys.modules[type(service).__module__]
        channel = app.registry.channels["telegram"]
        monkeypatch.setattr(module.tunnel, "Tunnel", Route)
        monkeypatch.setattr(channel.bot, "call", lambda method, **kw: buttons.append(kw))
        monkeypatch.delenv("ELY_MINIAPP_QUICK_TUNNEL", raising=False)
        assert callable(getattr(service, "start", None))
        service.start()
        assert not targets
        service.stop()
        monkeypatch.setenv("ELY_MINIAPP_QUICK_TUNNEL", "1")
        service.start()
        service.start()
        assert len(targets) == 1
        host, port = targets[0]
        assert host == "127.0.0.1" and port > 0
        assert channel.webapp_url() == "https://demo.trycloudflare.com/telegram"
        assert [item["chat_id"] for item in buttons] == [72, 73]
        with urllib.request.urlopen(f"http://{host}:{port}/telegram", timeout=4) as res:
            assert res.status == 200
        with pytest.raises(HTTPError) as error:
            urllib.request.urlopen(f"http://{host}:{port}/api/control", timeout=4)
        assert error.value.code == 404
        service.stop()
        assert not channel.webapp_url()
        assert len(buttons) == 4
        cfg.raw_sections["miniapp"]["quick_tunnel"] = False
        service.start()
        assert len(targets) == 1
        service.stop()
        cfg.raw_sections["miniapp"].pop("quick_tunnel")
        cfg.telegram.webapp_url = "https://mini.example.org"
        service.start()
        assert len(targets) == 1
        service.stop()
        cfg.legacy_profile = False
        cfg.telegram.webapp_url = ""
        service.start()
        assert len(targets) == 1


def test_retry_temporary_button_without_repeating_success(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "telegram local_web miniapp")
    cfg.telegram.enabled = True
    with closing(App(cfg)) as app:
        channel = app.registry.channels["telegram"]
        service = app.registry.services["miniapp"]
        service.poll = 0.01
        attempts = []

        def record(method, **kw):
            attempts.append(kw["chat_id"])
            if len(attempts) == 1:
                raise RuntimeError("offline")

        monkeypatch.setattr(channel.bot, "call", record)
        service.on_url("https://demo.trycloudflare.com").join(3)
        assert attempts == [72, 73, 72]


@pytest.mark.parametrize("consent", [True, False])
def test_tunnel_wizard(monkeypatch, consent):
    from distribution import wizard
    from ely.i18n import pack

    args = SimpleNamespace(origin="", quick_tunnel=False)
    monkeypatch.setattr("shutil.which", lambda _: "/fake/cloudflared")
    wizard.miniapp(args, pack("ru")["setup"], lambda *_: "https://mini.example.org", lambda *_: consent)
    assert args.quick_tunnel == consent
    assert args.origin == ("" if consent else "https://mini.example.org")
