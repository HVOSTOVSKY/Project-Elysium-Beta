"""A delayed service start may not outlive its registry entry."""

from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from ely import app as application
from ely.kernel import Context, Manifest, Plugin, Status
from ely.kernel.registry import Loaded, Registry


@pytest.mark.parametrize("change", ["before_retry", "during_retry", "initial_error", "initial_success", "live"])
def test_background_start_belongs_to_original_registration(tmp_path, monkeypatch, change):
    ctx = Context(SimpleNamespace(), Mock(), Mock(), Mock(), tmp_path)
    app = application.App.__new__(application.App)
    registry = app.registry = Registry(ctx, [])
    app.background_retry_delays = (0,)
    pending = []

    def deferred(*, target, **kwargs):
        return SimpleNamespace(start=lambda: pending.append(target))

    monkeypatch.setattr(application, "threading", SimpleNamespace(Thread=deferred, Event=Event))

    def register():
        service = Plugin()
        service.manifest = Manifest("relay")
        service.setup(ctx)
        service.start = Mock()
        service.stop = Mock()
        registry.services["relay"] = service
        registry.plugins["relay"] = entry = Loaded(service.manifest, service)
        return entry, service

    previous, original = register()

    def replace():
        registry._unwire(previous)
        register()

    def start():
        if original.start.call_count == 1:
            if change in {"initial_error", "initial_success"}:
                replace()
            if change != "initial_success":
                raise OSError("network unavailable")
        elif change == "during_retry":
            replace()

    original.start.side_effect = start
    try:
        started = app.start_background()
        if change == "before_retry":
            replace()
        for task in pending:
            task()
        assert started == []
        if change == "live":
            assert registry.services["relay"] is original
            assert original.start.call_count == 2
            assert previous.status is Status.LOADED and not previous.error
            original.stop.assert_not_called()
        else:
            assert original.start.call_count == (2 if change == "during_retry" else 1)
            if change in {"during_retry", "initial_success"}:
                original.stop.assert_called_once()
            assert previous.status is Status.DISABLED and original.ctx is None
            current = registry.plugins["relay"]
            assert current.status is Status.LOADED and not current.error
            current.instance.start.assert_not_called()
            current.instance.stop.assert_not_called()
    finally:
        registry.teardown()


@pytest.fixture
def relays(tmp_path, monkeypatch):
    app = application.App.__new__(application.App)
    ctx = Context(SimpleNamespace(), Mock(), Mock(), Mock(), tmp_path)
    registry = app.registry = Registry(ctx, [])
    app.background_retry_delays = (0, 0, 0)
    pending = []

    def deferred(*, target, **kwargs):
        return SimpleNamespace(start=lambda: pending.append(target))

    monkeypatch.setattr(application, "threading", SimpleNamespace(Thread=deferred, Event=Event))
    for name in ("chat", "studio"):
        service = Plugin()
        service.setup(ctx)
        service.start = Mock(side_effect=[OSError("offline"), None])
        service.stop = Mock()
        service.manifest = Manifest(name)
        registry.services[name] = service
        registry.plugins[name] = Loaded(service.manifest, service)
    try:
        yield app, pending, registry.services["chat"], registry.services["studio"]
    finally:
        registry.teardown()


@pytest.mark.parametrize("only", [set(), {"studio"}, {"missing"}])
def test_partial_restart_keeps_unrelated_retries(relays, only):
    app, pending, chat, studio = relays
    studio.start.side_effect = None
    assert app.start_background(only={"chat"}) == []
    app.start_background(only=only)
    for task in pending:
        task()
    assert chat.start.call_count == 2
    assert app.registry.plugins["chat"].status is Status.LOADED
    assert studio.start.call_count == int("studio" in only)


def test_successful_manual_restart_clears_start_failure_and_retires_retry(relays):
    app, pending, chat, _ = relays
    entry = app.registry.plugins["chat"]
    assert app.start_background(only={"chat"}) == []
    assert entry.status is Status.FAILED
    assert app.start_background(only={"chat"}) == ["chat"]
    pending[0]()
    assert chat.start.call_count == 2
    assert entry.status is Status.LOADED and not entry.error


@pytest.mark.parametrize("phase", ["initial", "retry"])
def test_old_start_cannot_stop_new_start_of_same_object(relays, phase):
    app, pending, chat, _ = relays
    started = []

    def overlap():
        if phase == "retry" and chat.start.call_count == 1:
            raise OSError("offline")
        chat.start.side_effect = None
        started.extend(app.start_background(only={"chat"}))

    chat.start.side_effect = overlap
    assert app.start_background(only={"chat"}) == []
    for task in pending:
        task()
    assert started == ["chat"]
    chat.stop.assert_not_called()
    assert app.registry.plugins["chat"].status is Status.LOADED


@pytest.mark.parametrize("alias", ["chat", "inbox"])
def test_shared_channel_and_service_report_each_name_once(relays, alias):
    app, _, chat, _ = relays
    chat.start.side_effect = None
    app.registry.channels[alias] = chat
    assert app.start_background(only={"chat", alias}) == list(dict.fromkeys(["chat", alias]))
    chat.start.assert_called_once()


def test_stop_cancels_retries_across_multiple_start_batches(relays):
    app, pending, chat, studio = relays
    app.start_background(only={"chat"})
    app.start_background(only={"studio"})
    app.stop_background()
    for task in pending:
        task()
    for service in (chat, studio):
        assert service.start.call_count == 1
        service.stop.assert_called_once()
