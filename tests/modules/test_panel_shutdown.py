"""Shutdown must not close an active agent or accept a new turn after shutdown."""
import logging
import threading
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from modules.communications.local_web.plugin import LocalWebPlugin


def panel(tmp_path):
    plugin = LocalWebPlugin()
    plugin.setup(NS(cfg=NS(paths=NS(home=tmp_path), webui={}), log=logging.getLogger("test")))
    plugin.app = NS(registry=NS(plugins={}), clients={}, agent=Mock())
    plugin.unified_safe = lambda: 0
    plugin.owner_scope = lambda: "web:local"
    return plugin


@pytest.mark.parametrize("failed", [True, False])
def test_active_turn_closes_once_on_shutdown(tmp_path, failed):
    web = panel(tmp_path)
    started, release, closed = (threading.Event() for _ in range(3))
    errors, events = [], []

    def ask(text):
        started.set()
        assert release.wait(5)
        events.append("finished")
        if failed:
            raise ValueError("model unavailable")
        return NS(text="ok", stopped="", steps=1, tool_calls=0)

    def close():
        events.append("closed")
        closed.set()

    def run():
        try:
            web.chat("test")
        except Exception as exc:
            errors.append(str(exc))

    web._agent = NS(scope="web:local", notify=Mock(), stream_text=False, ask=ask, close=close)
    thread = threading.Thread(target=run)
    thread.start()
    try:
        assert started.wait(3), errors
        web.stop()
        assert not closed.is_set()
    finally:
        release.set()
        thread.join(5)
    assert not thread.is_alive()
    assert errors == (["model unavailable"] if failed else [])
    assert closed.wait(2)
    web.stop()
    assert web._agent is None
    assert events == ["finished", "closed"]


def test_shutdown_rejects_queued_and_background_requests(tmp_path):
    web = panel(tmp_path)
    web.stop()
    for start in (web.chat, web.chat_send):
        with pytest.raises(ValueError):
            start("after shutdown")
    web.app.agent.assert_not_called()
    assert web._jobs == {}


def test_stop_during_another_channels_turn(tmp_path):
    web = panel(tmp_path)
    closed = threading.Event()
    web._agent = NS(close=closed.set)
    with web.unified_lock():
        web.stop()
        assert not closed.is_set()
    assert closed.wait(2)
