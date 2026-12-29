"""Draft control and explicitly authorised actions stay in their originating topic."""

from contextlib import closing
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_sticker_catalog import catalog
from test_telegram_topics import bot as bot
from test_workstation_port import prepare

from ely.app import App
from ely.core.scope import reset_role, reset_scope, set_role, set_scope
from modules.communications.telegram.api import Bot, TelegramError
from modules.communications.telegram.turns import Job


def test_stop_draft_matches_topic_and_active_agent(bot, monkeypatch):
    with bot() as c:
        channel = c.transport
        stopped = Mock()
        draft = channel.rich.bot.draft = Mock(return_value=True)

        def agent(**kwargs):
            def ask(text):
                kwargs["on_event"](
                    "text_delta",
                    {"text": "The last boat left the harbour before sunrise."},
                )
                key = draft.call_args.args[1]
                data = {"chat": {"id": 72, "type": "private"}, "draft_id": key}
                for wrong in (
                    {},
                    {"message_thread_id": 8},
                    {"message_thread_id": 7.0},
                    {"message_thread_id": 7, "from": {"id": 72.0}},
                ):
                    channel.inbox.stop_preview({**data, **wrong})
                    stopped.assert_not_called()
                for _ in range(2):
                    channel.inbox.stop_preview({**data, "message_thread_id": 7})
                return SimpleNamespace(text="must be cancelled")

            return SimpleNamespace(ask=ask, force_stop=stopped, close=lambda: None)

        monkeypatch.setattr(c.app, "agent", agent)
        channel.inbox.accept(1, "72", "72", "where", 10, thread=7)
        channel.inbox.drain()
        stopped.assert_called_once()
        assert not c.sent


def test_draft_hides_internal_blocks_and_local_paths(bot, monkeypatch):
    with bot() as c:
        draft = c.transport.rich.bot.draft = Mock(return_value=True)
        phrase = "I saw the light in the window and heard the bell."

        def agent(**kwargs):
            def ask(text):
                for marker in (
                    "<analysis>",
                    "</think>",
                    "<reasoning>",
                    "<tool_call>",
                    "\n**Варианты действий:** ",
                    "\n[RECORDS]",
                    "\n選択肢：",
                    "\n选项：",
                    "\nOptions:",
                    "\n![art](/tmp/",
                ):
                    kwargs["on_event"](
                        "text_delta", {"text": phrase + marker + "private"}
                    )
                return SimpleNamespace(text=phrase)

            return SimpleNamespace(ask=ask, close=lambda: None)

        monkeypatch.setattr(c.app, "agent", agent)
        c.send("where", room=72)
        assert [x.args[2] for x in draft.call_args_list] == [phrase + " ▍"]


@pytest.mark.parametrize(
    "error,expected",
    [
        ("HTTP 400 Bad Request: unsupported draft", 1),
        ("HTTP 502: upstream method not found", 0),
    ],
)
def test_rejected_draft_fallback_only_for_definite_rejections(
    bot, monkeypatch, error, expected
):
    with bot() as c:
        tg = c.transport.rich
        tg.bot.draft = Mock(side_effect=TelegramError(error))
        tg.bot.send = Mock(return_value={"message_id": 38, "message_thread_id": 7})
        tg.bot.delete = Mock()

        def agent(**kwargs):
            def ask(text):
                kwargs["on_event"](
                    "text_delta",
                    {"text": "The ferry arrived exactly five minutes before sunset."},
                )
                return SimpleNamespace(text="Yes.")

            return SimpleNamespace(ask=ask, close=lambda: None)

        monkeypatch.setattr(c.app, "agent", agent)
        c.send("where", room=72)
        assert tg.bot.send.call_count == tg.bot.delete.call_count == expected
        if expected:
            assert tg.bot.send.call_args.kwargs["thread"] == 7
            tg.bot.delete.assert_called_once_with(72, 38)


@pytest.fixture
def tools(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "telegram")
    cfg.telegram.admin_chats = ["72"]
    catalog(tmp_path)
    with closing(App(cfg)) as app:
        tg = app.registry.channels["telegram"]
        tg.bot = Bot("fixture")
        tg.bot.call = Mock(
            return_value={"message_id": 36, "chat": {"id": 72}, "message_thread_id": 7}
        )
        job = Job(72, "Hello", 16, "", thread=7, stop=Event())
        token = tg.active_turn.set(job)
        incoming = tg.incoming.set(("72", 16))
        scope = set_scope("telegram:72#t7")
        try:
            yield tg, job
        finally:
            reset_scope(scope)
            tg.incoming.reset(incoming)
            tg.active_turn.reset(token)


def test_authorised_sticker_poll_and_quote_keep_topic(tools):
    tg, job = tools
    assert tg.send_sticker("happy") == "OK"
    assert tg.ask_poll("Next?", ["A", "B"]) == "OK"
    assert tg.reply_with_quote("There", "Hello") == "OK"
    calls = tg.bot.call.call_args_list
    assert [call.args[0] for call in calls] == [
        "sendSticker",
        "sendPoll",
        "sendMessage",
    ]
    assert all(call.kwargs["message_thread_id"] == job.thread for call in calls)
    assert calls[-1].kwargs["reply_parameters"]["message_id"] == 16
    tg.bot.call.return_value = True
    assert tg.react_to_message("👍") == "OK"
    assert tg.bot.call.call_args.kwargs["message_id"] == 16


def test_no_spill_or_charge_for_mismatched_topic(tools):
    tg, job = tools
    tg.bot.call.return_value = {
        "message_id": 38,
        "chat": {"id": 72},
        "message_thread_id": 8,
    }
    with pytest.raises(TelegramError):
        tg.send_sticker("happy")
    assert tg._gap.allow(72, file_id="F1") == ""
    with pytest.raises(TelegramError):
        tg.ask_poll("Next?", ["A", "B"])
    assert tg.bot.call.call_count == 2


def test_no_actions_from_foreign_cancelled_or_guest_context(tools):
    tg, job = tools

    def denied():
        with pytest.raises((PermissionError, ValueError)):
            tg.send_sticker("happy")
        with pytest.raises((PermissionError, ValueError)):
            tg.reply_with_quote("There", "Hello")

    for other in (
        "telegram:72#t8",
        "telegram:72",
        "telegram:73#t7",
        "tg:72#t7",
        "telegram:72#t07",
    ):
        token = set_scope(other)
        try:
            denied()
        finally:
            reset_scope(token)
    role = set_role("guest")
    try:
        denied()
    finally:
        reset_role(role)
    job.stop.set()
    denied()
    tg.bot.call.assert_not_called()
