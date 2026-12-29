"""A channel with its own polling loop must not share the generic reader."""

import signal
from contextlib import closing
from types import SimpleNamespace

import pytest
from test_workstation_port import prepare

from ely.app import App
from ely.run import launch


@pytest.fixture
def channel(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "telegram")
    events = []
    signals = {}

    def fake_signal(number, handle):
        return signals.setdefault(number, handle)

    class Channel:
        def __init__(self):
            self.agents = {"original": ("agent", 0)}

        def start(self):
            events.append("start")
            signals[signal.SIGTERM]()

        def stop(self):
            events.append("stop")

    monkeypatch.setattr(signal, "signal", fake_signal)
    monkeypatch.setattr("ely.run.Transport", lambda *args: pytest.fail("duplicate transport"))
    with closing(App(cfg)) as app:
        native = Channel()
        monkeypatch.setitem(app.registry.channels, "telegram", native)
        yield app, native, events


def test_registered_channel_owns_its_loop_and_agent_state(channel):
    app, native, events = channel
    original = native.agents
    assert launch(app, SimpleNamespace(channel=["telegram", "telegram"])) == 0
    assert events == ["start", "stop"]
    assert native.agents is original


def test_rejected_channel_start_cleans_up_and_does_not_fall_back(channel):
    app, native, events = channel

    def reject():
        events.append("start")
        raise OSError("offline")

    native.start = reject
    with pytest.raises(OSError, match="offline"):
        launch(app, SimpleNamespace(channel=["telegram"]))
    assert events == ["start", "stop"]


def test_channel_requires_configured_credentials_before_polling(channel):
    app, native, events = channel
    app.cfg.telegram.token = ""
    with pytest.raises(ValueError):
        launch(app, SimpleNamespace(channel=["telegram"]))
    assert not events


def test_channel_cannot_start_twice_through_services(channel):
    app, native, events = channel
    app.registry.services["worker"] = native
    app.cfg.raw_sections["services"] = {"enabled": ["worker"]}
    with pytest.raises(ValueError, match="already selected"):
        launch(app, SimpleNamespace(channel=["telegram"]))
    assert not events


@pytest.mark.parametrize("token", ["a/b", "a?b", "a#b"])
def test_channel_rejects_token_with_url_delimiters(channel, token):
    app, native, events = channel
    app.cfg.telegram.token = token
    with pytest.raises(ValueError):
        launch(app, SimpleNamespace(channel=["telegram"]))
    assert not events


def test_channel_rejects_empty_allowlist(channel):
    app, native, events = channel
    app.cfg.telegram.allowed_chats = []
    with pytest.raises(ValueError, match="allowlist"):
        launch(app, SimpleNamespace(channel=["telegram"]))
    assert not events
