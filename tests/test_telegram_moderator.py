"""Moderator privileges are explicit, private, revocable and isolated from attachments."""

from contextlib import closing
from types import SimpleNamespace

import pytest
from test_telegram_queue import message
from test_workstation_port import prepare

from ely.app import App
from ely.channels import Transport
from ely.conversation import Conversations


@pytest.fixture
def moderator(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "telegram")
    cfg.telegram.enabled = True
    cfg.telegram.admin_chats = ["72"]
    cfg.telegram.moderator_chats = ["73"]
    updates, sent, calls = [], [], []

    def api(method, url, headers, data):
        if url.endswith("getUpdates"):
            return {"ok": True, "result": updates.copy()}
        sent.append(data)
        return {"ok": True, "result": {"message_id": len(sent)}}

    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:

        def agent(**kwargs):
            def ask(text):
                calls.append((text, kwargs["role"], kwargs["session_id"]))
                return SimpleNamespace(text="Reply")

            return SimpleNamespace(ask=ask, close=lambda: None)

        monkeypatch.setattr(app, "agent", agent)
        client = Transport(chat, "telegram", {"users": [72, 73]}, "fixture", api)
        yield SimpleNamespace(
            cfg=cfg,
            app=app,
            chat=chat,
            updates=updates,
            sent=sent,
            calls=calls,
            client=client,
        )


def test_private_moderator_uses_own_session(moderator):
    c = moderator
    forwarded = message(2, 73, "forwarded")
    forwarded["message"]["forward_origin"] = {"type": "hidden_user"}
    c.updates.extend(
        [message(1, 73, "direct"), forwarded, message(3, 72, "admin without work pin")]
    )
    c.client.poll()
    c.chat.reply("telegram:73", "outside transport")
    c.updates.append(message(4, 73, "again"))
    c.client.poll()
    c.cfg.telegram.moderator_chats.clear()
    c.updates.append(message(5, 73, "demoted"))
    c.client.poll()
    assert c.calls == [
        ("direct", "moderator", None),
        ("forwarded", "guest", None),
        ("admin without work pin", "guest", None),
        ("outside transport", "guest", None),
        ("again", "moderator", None),
        ("demoted", "guest", None),
    ]


@pytest.mark.parametrize("change", ["demotion", "promotion", "forwarded", "other_bot"])
def test_no_privilege_change_in_queued_text(moderator, change):
    c = moderator
    if change == "promotion":
        c.cfg.telegram.moderator_chats.clear()
    event = message(1, 73, "queued")
    if change == "forwarded":
        event["message"]["via_bot"] = {"id": 23}
    if change == "other_bot":
        c.client = Transport(
            c.chat, "telegram", {"users": [73]}, "another", c.client.call
        )
    c.updates.append(event)
    c.client.inbox.background = True
    c.client.poll()
    assert not c.calls
    if change == "demotion":
        c.cfg.telegram.moderator_chats.clear()
    if change == "promotion":
        c.cfg.telegram.moderator_chats.append("73")
    c.client.inbox.drain()
    assert all(role == "guest" for text, role, _ in c.calls)
    if change == "demotion":
        assert not c.calls and not c.sent
    elif change != "other_bot":
        assert len(c.calls) == 1


@pytest.mark.parametrize("revoke", [True, False])
def test_moderator_tools_and_inflight_revocation(moderator, monkeypatch, revoke):
    from ely.core.llm import Reply, ToolCall
    from ely.kernel.contracts import ToolSpec

    c = moderator
    app = c.app
    actions = []
    requests = []
    monkeypatch.setattr(app, "agent", App.agent.__get__(app))
    monkeypatch.setattr(app.llm, "count", lambda text: (len(text) + 2) // 3)
    names = ["model_status", "read_file", "shell"]
    for name in names:
        spec = ToolSpec(
            name,
            name,
            {"type": "object", "properties": {}},
            lambda n=name: actions.append(n) or "sample",
            core=True,
        )
        monkeypatch.setitem(app.registry.tools, name, spec)

    def model(messages, **kwargs):
        requests.append(True)
        if len(requests) == 1:
            if revoke:
                c.cfg.telegram.moderator_chats.clear()
            return Reply(
                tool_calls=[ToolCall(str(i), n, {}) for i, n in enumerate(names)]
            )
        return Reply(content="Diagnostic reply")

    monkeypatch.setattr(app.llm, "chat", model)
    c.updates.append(message(1, 73, "Is the model running?"))
    c.client.poll()
    assert requests
    assert actions == ([] if revoke else ["model_status"])
    assert ("Diagnostic reply" in str(c.sent)) == (not revoke)
    if revoke:
        assert not c.sent
        assert not c.client.db.execute("SELECT * FROM channel_pending").fetchall()
        assert not c.client.db.execute(
            "SELECT * FROM channel_delivery WHERE body IS NOT NULL"
        ).fetchall()
