"""The classic desktop can attach to a live service without opening another profile."""

import os
import socket
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from ely import classic_panel as panel

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux") or not hasattr(socket, "SO_PEERCRED"),
    reason="Linux process credentials",
)


@pytest.fixture
def app(tmp_path):
    (tmp_path / "serve.lock").write_text(str(os.getpid()))
    web = SimpleNamespace(port=18770, server=object(), access_key="fixture-key")
    registry = SimpleNamespace(channels={"local_web": web})
    cfg = SimpleNamespace(paths=SimpleNamespace(home=tmp_path), locale="ru")
    return SimpleNamespace(registry=registry, cfg=cfg)


def test_panel_handshake_is_bound_to_process_and_profile(app, monkeypatch):
    home = app.cfg.paths.home
    binary = home / "app/bin/elysium-desktop"
    binary.parent.mkdir(parents=True)
    binary.touch()
    launch = Mock(return_value=SimpleNamespace(returncode=0))
    monkeypatch.setattr(panel.subprocess, "run", launch)
    with panel.publish(app):
        assert panel.open_window(app.cfg) == 0
        args, kwargs = launch.call_args
        assert args == ([str(binary)],)
        assert kwargs["env"]["ELY_WORKSTATION_KEY"] == "fixture-key"
        assert kwargs["env"]["ELY_WORKSTATION_PORT"] == "18770"
        assert (
            "ELY_WORKSTATION_KEY" not in os.environ
            or os.environ["ELY_WORKSTATION_KEY"] != "fixture-key"
        )
        other = home / "other"
        other.mkdir()
        (other / "serve.lock").write_text(str(os.getpid()))
        with pytest.raises(OSError):
            panel.connect(other)
        (home / "serve.lock").write_text(str(os.getpid() + 1))
        with pytest.raises(PermissionError):
            panel.connect(home)
    with pytest.raises(OSError):
        panel.connect(home)
    assert not any(
        "fixture-key" in p.read_text() for p in home.rglob("*") if p.is_file()
    )


def test_foreign_peer_cannot_receive_key(app, monkeypatch):
    home = app.cfg.paths.home
    with panel.publish(app):
        monkeypatch.setattr(panel, "_same_user", lambda sock: False)
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as peer:
            peer.settimeout(2)
            peer.connect(panel.address(home))
            assert peer.recv(128) == b""


def test_no_panel_when_web_is_disabled(app):
    app.registry.channels["local_web"].server = None
    with panel.publish(app), pytest.raises(OSError):
        panel.connect(app.cfg.paths.home)
