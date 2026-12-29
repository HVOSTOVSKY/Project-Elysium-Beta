"""Check lifetimes of the bus, services, transactions and modules."""

import sqlite3
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from ely.app import App
from ely.core.store import Store
from ely.core.vram import VramLoan
from ely.kernel import Bus, Journal, flags
from ely.kernel.notify import deliver
from ely.kernel.progress import make_reporter
from modules.communications.telegram.plugin import Telegram


def test_failed_hook_cannot_publish_partial_data_or_cancel():
    bus = Bus()

    def broken(event):
        event.data["sample"].append(2)
        event.cancel("откат")
        raise ValueError("ошибка подписчика")

    bus.on("turn.start", broken)
    result = bus.emit_sync("turn.start", sample=[1])
    assert result.outcomes[0].state == "failed"
    assert result.data["sample"] == [1]
    assert not result.cancelled


def test_closed_bus_does_not_create_another_pool():
    bus = Bus()
    listener = Mock()
    bus.on("demo", listener)
    bus.close()
    bus.notify("demo")
    bus.close()
    listener.assert_not_called()


def test_vram_required_refuses_if_server_did_not_stop():
    models = SimpleNamespace(
        current="previous",
        model_start=Mock(),
        release_vram=lambda: "llama-server не умер даже по SIGKILL (pid 55)",
    )
    with (
        pytest.raises(RuntimeError, match="не удалось освободить"),
        VramLoan(models, required=True, retry_seconds=0),
    ):
        pytest.fail("память не освобождена")
    models.model_start.assert_not_called()


def test_vram_restore_failure_is_not_reported_as_success():
    models = SimpleNamespace(
        current="previous",
        release_vram=lambda: "остановлен",
        model_start=lambda _: "ОШИБКА: модель не поднялась",
    )
    log = []
    loan = VramLoan(models, log.append)
    loan.take()
    assert loan.give_back() == ""
    assert "НЕ ВЫШЛО" in log[-1]


def test_channel_does_not_swap_numeric_text_and_chat(tmp_path):
    tg = Telegram.__new__(Telegram)
    tg.tg = SimpleNamespace(admin_chats=["123"], allowed_chats=["123"], enabled=True)
    tg.owner_only = True
    tg.notifications = True
    tg.bot = Mock()
    tg.bot.send.return_value = {"message_id": 1}
    app = SimpleNamespace(
        registry=SimpleNamespace(channels={"telegram": tg}),
        journal=Journal(tmp_path, "demo"),
    )
    sent = deliver(app, "321", chat_id=123)
    tg.bot.send.assert_called_once_with(123, "321", prose=True)
    assert sent == ["telegram", "journal"]
    assert app.journal.read()[0]["kind"] == "notify"
    tg.bot = None
    assert deliver(app, "offline", chat_id=123) == ["journal"]


def test_journal_recovers_after_invalid_rows_and_utf8_tail(tmp_path):
    journal = Journal(tmp_path, "demo")
    journal.write("message", message={"role": "assistant", "content": "первая"})
    journal.complete()
    with journal.path.open("ab") as f:
        f.write(b'null\n[]\n{"content":"\xd1')
    assert journal.is_complete()
    assert [m["content"] for m in journal.messages()] == ["первая"]


def test_progress_identity_is_owned_by_dispatch():
    events = []
    make_reporter(on_unknown=events.append)("job", {"kind": "other"})
    assert events == [{"kind": "job"}]


def test_failed_flag_write_does_not_change_effective_setting(monkeypatch):
    monkeypatch.setattr(flags, "_store", None)
    monkeypatch.setattr(flags, "_OVR", {})
    store = SimpleNamespace(set_user_setting=Mock(side_effect=OSError("disk full")))
    with pytest.raises(OSError):
        flags.set_value(store, "daily", "enabled", True)
    assert not flags.overridden("daily")


def test_close_cancels_network_retry_and_closes_db(tmp_path):
    app = App.__new__(App)
    app.store = Store(tmp_path / "app.db")
    app.bus = Bus()
    service = SimpleNamespace(
        start=Mock(side_effect=[OSError("offline"), None]), stop=Mock()
    )
    app.registry = SimpleNamespace(
        services={"sample": service}, channels={}, plugins={}, teardown=Mock()
    )
    app.background_retry_delays = (0.1,)
    app.start_background()
    app.close()
    for worker in threading.enumerate():
        if worker.name == "retry-sample":
            worker.join(1)
    assert service.start.call_count == 1
    with pytest.raises(sqlite3.ProgrammingError):
        app.store.db.execute("select 1")


def test_failed_flag_clear_keeps_the_previous_value(monkeypatch):
    store = SimpleNamespace(set_user_setting=Mock(side_effect=OSError("disk full")))
    monkeypatch.setattr(flags, "_store", store)
    monkeypatch.setattr(flags, "_OVR", {"daily": {"enabled": False}})
    with pytest.raises(OSError):
        flags.clear("daily")
    assert flags.get("daily", "enabled", True) is False


def test_shutdown_during_retry_stops_the_late_service(tmp_path):
    app = App.__new__(App)
    app.store = Store(tmp_path / "app.db")
    app.bus = Bus()
    started, release, running = threading.Event(), threading.Event(), threading.Event()

    def start():
        if not started.is_set():
            started.set()
            raise OSError("offline")
        entered.set()
        if not release.wait(5):
            raise RuntimeError("cancelled")
        running.set()

    entered = threading.Event()
    service = SimpleNamespace(start=start, stop=running.clear)
    app.registry = SimpleNamespace(
        services={"late": service}, channels={}, plugins={}, teardown=Mock()
    )
    app.background_retry_delays = (0,)
    app.start_background()
    try:
        assert entered.wait(3)
        app.close()
    finally:
        release.set()
    for worker in threading.enumerate():
        if worker.name == "retry-late":
            worker.join(3)
            assert not worker.is_alive()
    assert not running.is_set()


def test_teardown_failure_still_closes_the_store(tmp_path):
    app = App.__new__(App)
    app.store = Store(tmp_path / "app.db")
    app.bus = Bus()
    app.registry = SimpleNamespace(
        services={}, channels={}, teardown=Mock(side_effect=RuntimeError("failed"))
    )
    with pytest.raises(RuntimeError, match="failed"):
        app.close()
    with pytest.raises(sqlite3.ProgrammingError):
        app.store.db.execute("SELECT 1")
