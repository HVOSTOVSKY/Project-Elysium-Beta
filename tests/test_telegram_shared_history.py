"""Verify consent, serialization and context across the private panel and bot."""

from contextlib import closing
from threading import Event, Thread
from unittest.mock import Mock

import pytest
from test_workstation_port import prepare

from ely.app import App
from ely.channels import Transport
from ely.conversation import Conversations
from ely.core.llm import Reply


@pytest.fixture()
def linked(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web telegram")
    cfg.telegram.enabled = True
    cfg.telegram.admin_chats = ["72", "73"]
    cfg.telegram.owner_work_chat = "72"
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        wire = Mock(
            side_effect=lambda method, url, headers, data: {
                "ok": True, "result": {"message_id": 51, "chat": {"id": data["chat_id"]}}
            }
        )
        t = Transport(chat, "telegram", {"users": [72, 73]}, "fixture", wire)
        monkeypatch.setattr(t.rich.bot, "send", Mock(return_value={"message_id": 91}))
        monkeypatch.setattr(app.llm, "count", lambda text: len(text) // 3)
        monkeypatch.setattr(
            app.llm, "chat", Mock(return_value=Reply(content="Filed", finish="stop"))
        )
        monkeypatch.setattr(app.llm, "chat_json", lambda *a, **k: {"kind": "chat"})
        panel = app.registry.plugins["local_web"].instance
        yield t, panel, app.llm.chat


def ask(t, number, text, room="72", direct=True):
    t.inbox.accept(number, room, room, text, number, direct=direct)
    t.inbox.drain()


def history(panel):
    return [x["text"] for x in panel.chat_history()["messages"]]


def test_private_owner_panel_bidirectional_history_and_reset(linked):
    t, panel, model = linked
    ask(t, 1, "private-telegram-first")
    panel.chat("private-panel-first")
    assert "private-telegram-first" not in str(model.call_args)
    assert panel.set_unified(True)["unified"]
    panel.chat("opening-in-panel")
    ask(t, 2, "continue-in-telegram")
    assert "opening-in-panel" in str(model.call_args)
    assert "private-telegram-first" not in str(model.call_args)
    assert history(panel)[-2:] == ["continue-in-telegram", "Filed"]
    assert t.call.call_count == 2
    panel.chat("return-to-panel")
    assert "continue-in-telegram" in str(model.call_args)
    assert history(panel).count("continue-in-telegram") == 1
    panel.chat_reset()
    ask(t, 3, "after-reset")
    assert "return-to-panel" not in str(model.call_args)
    assert history(panel) == ["after-reset", "Filed"]
    panel.set_unified(False)
    ask(t, 4, "disconnected")
    assert "after-reset" not in str(model.call_args)
    assert "disconnected" not in history(panel)


def test_only_pinned_direct_text_shares_history(linked):
    t, panel, model = linked
    panel.set_unified(True)
    panel.chat("private-in-panel")
    ask(t, 1, "other-admin", "73")
    assert "private-in-panel" not in str(model.call_args)
    ask(t, 2, "forwarded", direct=False)
    assert "private-in-panel" not in str(model.call_args)
    t.rich.tg.owner_work_chat = ""
    ask(t, 3, "no-pin")
    assert "private-in-panel" not in str(model.call_args)
    assert history(panel) == ["private-in-panel", "Filed"]


def test_queued_text_is_bound_to_original_consent(linked):
    t, panel, model = linked
    t.inbox.accept(1, "72", "72", "unlinked", 1, direct=True)
    panel.set_unified(True)
    t.inbox.drain()
    assert "unlinked" not in history(panel)
    t.inbox.accept(2, "72", "72", "withdrawn", 2, direct=True)
    panel.set_unified(False)
    panel.set_unified(True)
    t.inbox.drain()
    assert t.call.call_count == 1
    assert model.call_count == 1
    assert "withdrawn" not in history(panel)


def test_telegram_serializes_with_panel_and_honours_cancellation(linked):
    t, panel, model = linked
    panel.set_unified(True)
    t.inbox.accept(1, "72", "72", "held", 1, direct=True)
    started = Event()

    def process():
        started.set()
        t.inbox.drain()

    worker = Thread(target=process)
    with panel.unified_lock():
        worker.start()
        assert started.wait(3)
        worker.join(0.25)
        assert worker.is_alive()
        t.inbox.accept(2, "72", "72", "/stop", 2, direct=True)
    worker.join(4)
    assert not worker.is_alive()
    model.assert_not_called()
    assert "held" not in history(panel)
    assert t.call.call_count == 1


def test_first_message_via_telegram_registers_shared_history(linked):
    t, panel, model = linked
    panel.set_unified(True)
    ask(t, 1, "first-after-link")
    saved = t.db.execute(
        "SELECT s.scope FROM messages m JOIN sessions s ON m.session_id=s.id "
        "WHERE m.session_id=? AND m.role='user' AND m.content=?",
        (panel.WEB_SESSION, "first-after-link"),
    ).fetchone()
    assert saved and saved[0] == panel.owner_scope()


def test_partial_miniapp_keeps_work_cards_without_game_handler(tmp_path, monkeypatch):
    from test_owner_work import PLAN

    cfg = prepare(tmp_path, monkeypatch, "telegram gm goals verify local_web")
    cfg.telegram.admin_chats = ["72"]
    with closing(App(cfg)) as app:
        panel = app.registry.plugins["local_web"].instance
        app.registry.services["goals"].work.create(
            "web-local", "web:local", "private request", PLAN
        )
        owner = {"owner": True, "role": "admin", "user": {"id": 72}}
        assert "game" in panel.telegram_home(owner, {})["features"]
        monkeypatch.setattr(panel, "telegram_g_parties", None)
        status, home = panel.telegram_call("GET", "home", owner, {})
        assert status == 200 and "game" not in home["features"]
        assert home["work"][0]["title"] == PLAN["title"]
        assert "private request" not in str(home)
        assert panel.telegram_call("GET", "g_parties", owner, {})[0] == 404
        assert "work" not in panel.telegram_home(dict(owner, owner=False), {})
