"""Exercise delivery losses across actual Telegram inbox and process restarts."""

from contextlib import closing
from unittest.mock import Mock

import pytest
from test_workstation_port import prepare

from ely.app import App
from ely.channels import Transport
from ely.conversation import Conversations


class PowerLoss(BaseException):
    pass


def receipt(number):
    return {"ok": True, "result": {"chat": {"id": 72}, "message_id": number}}


@pytest.mark.parametrize("failure", [TimeoutError(), OSError("HTTP 502"), PowerLoss()])
def test_restart_after_accepted_part(tmp_path, monkeypatch, failure):
    cfg = prepare(tmp_path, monkeypatch, "telegram")
    generated = Mock(side_effect=["old", "new"])
    accepted = []

    def call(method, url, headers, data):
        accepted.append(data["rich_message"]["markdown"])
        if len(accepted) == 2:
            raise failure
        return receipt(len(accepted))

    def connect(chat):
        monkeypatch.setattr(chat, "reply", generated)
        channel = Transport(chat, "telegram", {"users": [72]}, "fixture", call)
        monkeypatch.setattr(
            channel.rich,
            "parts",
            lambda answer: ["start", "lost", "tail"] if answer == "old" else ["next"],
        )
        return channel

    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        t = connect(chat)
        t.inbox.accept(1, "72", "72", "first", 1)
        t.inbox.accept(2, "72", "72", "second", 2)
        with pytest.raises(type(failure)):
            t.inbox.drain()
        assert accepted == ["start", "lost"]
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        t = connect(chat)
        t.inbox.accept(1, "72", "72", "first", 1)
        t.inbox.drain()
        t.inbox.drain()
        assert accepted == ["start", "lost", "next"]
        assert generated.call_count == 2
        for table in ("channel_pending", "telegram_inbox", "telegram_voice_replies"):
            assert not t.db.execute(f"SELECT 1 FROM {table}").fetchone()
        assert not t.db.execute(
            "SELECT 1 FROM channel_delivery WHERE body IS NOT NULL"
        ).fetchone()


@pytest.mark.parametrize(
    "result", [None, False, {"message_id": True}, {"message_id": 8, "chat": {"id": 73}}]
)
def test_partial_receipt_blocks_tail_and_voice(tmp_path, monkeypatch, result):
    cfg = prepare(tmp_path, monkeypatch, "telegram")
    api = Mock(return_value={"ok": True, "result": result})
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        t = Transport(chat, "telegram", {"users": [72]}, "fixture", api)
        monkeypatch.setattr(chat, "reply", lambda *args: "private")
        monkeypatch.setattr(t.rich, "parts", lambda _: ["one", "two"])
        monkeypatch.setattr(t.inbox, "speak", Mock())
        t.inbox.accept(1, "72", "72", "test", 1)
        t.db.execute("INSERT INTO telegram_voice_replies VALUES(?,?,1)", (t.key, "1"))
        with pytest.raises(OSError, match="unconfirmed"):
            t.inbox.drain()
        t.inbox.drain()
        t.inbox.speak.assert_not_called()
        assert api.call_count == 1
        assert not t.db.execute("SELECT * FROM telegram_voice_replies").fetchall()
