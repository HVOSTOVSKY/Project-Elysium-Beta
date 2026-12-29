"""Exercise installed Telegram delivery while a conversation is already in progress."""

from contextlib import closing
from threading import Event, Thread
from types import SimpleNamespace

import pytest
from test_workstation_port import prepare

from ely.app import App
from ely.channels import Transport
from ely.conversation import Conversations


def test_busy_session_keeps_the_turn(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "telegram")
    selected, free = Event(), Event()
    calls, sent = [], []

    class Agent:
        @property
        def busy(self):
            selected.set()
            return not free.is_set()

        def ask(self, text):
            if self.busy:
                raise RuntimeError("already processing a turn")
            calls.append(text)
            return SimpleNamespace(text="received")

        def close(self):
            pass

    def call(method, url, headers, data):
        sent.append(data)
        return {"ok": True, "result": {"message_id": 1}}

    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        monkeypatch.setattr(app, "agent", lambda **kwargs: Agent())
        channel = Transport(chat, "telegram", {"users": [72]}, "fixture", call)
        worker = Thread(target=channel.deliver, args=(1, "72", "72", "next", 1))
        worker.start()
        try:
            assert selected.wait(3)
            worker.join(0.15)
            assert worker.is_alive() and not sent
        finally:
            free.set()
            worker.join(3)
        assert not worker.is_alive()
        channel.deliver(1, "72", "72", "next", 1)
        assert calls == ["next"]
        assert len(sent) == 1 and "received" in str(sent)


def message(number, room, text):
    return {
        "update_id": number,
        "message": {
            "message_id": number,
            "from": {"id": room},
            "chat": {"id": room, "type": "private"},
            "text": text,
        },
    }


def test_poll_receives_stop_before_model_start(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "telegram")
    selected, release, finished = Event(), Event(), Event()
    sent, calls = [], []
    batches = [
        [message(1, 72, "first")],
        [
            message(2, 72, "discard"),
            message(3, 73, "keep"),
            message(4, 72, "/stop"),
            message(5, 72, "fresh"),
        ],
    ]

    def call(method, url, headers, data):
        if url.endswith("getUpdates"):
            if len(batches) == 1:
                assert selected.wait(4)
            return {"ok": True, "result": batches.pop(0) if batches else []}
        if url.endswith("Message"):
            sent.append(data)
            if "fresh" in str(data):
                finished.set()
        return {"ok": True, "result": {"message_id": 1}}

    def make_agent(scope, **_kwargs):
        if scope == "telegram:72":
            selected.set()
            release.wait(8)

        def ask(text):
            calls.append((scope, text))
            return SimpleNamespace(text="answer " + text)

        return SimpleNamespace(ask=ask, close=lambda: None)

    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        monkeypatch.setattr(app, "agent", make_agent)
        channel = Transport(chat, "telegram", {"users": [72, 73]}, "fixture", call)
        reader = Thread(target=channel.run)
        reader.start()
        try:
            assert selected.wait(4)
            for _ in range(160):
                if channel.cursor() == "6":
                    break
                release.wait(0.025)
            assert channel.cursor() == "6", "polling blocked behind the current agent"
            release.set()
            assert finished.wait(3)
        finally:
            release.set()
            channel.stop.set()
            reader.join(5)
        assert not reader.is_alive()
        assert calls == [("telegram:73", "keep"), ("telegram:72", "fresh")]
        assert len(sent) == 3
        assert sum(chat.ui["stopped"] in str(item) for item in sent) == 1
        assert not any("discard" in str(item) or "first" in str(item) for item in sent)


def configure_work(tmp_path, monkeypatch):
    from ely.kernel.config import Config

    prepare(tmp_path, monkeypatch, "telegram verify goals")
    path = tmp_path / "ely.toml"
    with path.open("a", encoding="utf8") as stream:
        stream.write('enabled=true\nadmin_chats=["72","73"]\nowner_work_chat="72"\n')
    return Config.load(path)


def test_pinned_work_only_for_direct_authenticated_text(tmp_path, monkeypatch):
    from test_owner_work import PLAN, finish, respond

    from ely.core.llm import Reply
    from ely.core.work import input_metadata

    cfg = configure_work(tmp_path, monkeypatch)
    updates, sent = [], []

    def api(method, url, headers, data):
        if url.endswith("getUpdates"):
            return {"ok": True, "result": list(updates)}
        sent.append(data)
        return {"ok": True, "result": {"message_id": 1}}

    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        client = Transport(chat, "telegram", {"users": [72, 73]}, "fixture", api)
        goals = app.registry.plugins["goals"].instance
        seen = respond(app, monkeypatch, PLAN, [Reply(content="Read."), *finish()])
        updates.append(message(1, 72, "Check the brief"))
        client.poll()
        assert seen == [{"work_origin": "telegram", "recover_work_id": 0}]
        scope = "telegram:72"
        row = goals.work.current(
            client.inbox.work_session("72"), scope, statuses=("done",)
        )
        assert row and row["work_origin"] == "telegram" and not row["work_token"]
        assert input_metadata()["work_origin"] == ""
        assert len(sent) == 1 and sent[0]["chat_id"] == "72"
        seen = respond(
            app, monkeypatch, PLAN, [Reply(content="Guest") for _ in range(5)]
        )
        assert chat.reply(scope, "local impersonation") == "Guest"
        updates.append(message(2, 73, "other admin"))
        forwarded = message(3, 72, "forwarded")
        forwarded["message"]["forward_origin"] = {"type": "hidden_user"}
        updates.append(forwarded)
        client.poll()
        updates[:] = [message(4, 72, "changed bot")]
        Transport(chat, "telegram", {"users": [72]}, "another", api).poll()
        cfg.telegram.admin_chats.reverse()
        updates[:] = [message(5, 72, "revoked")]
        client.poll()
        assert not seen and len(sent) == 5
        assert all("Guest" in str(data) for data in sent[1:])


@pytest.mark.parametrize("pending", [False, True])
def test_recovery_after_restart_returns_to_owner_and_blocks_pending(
    tmp_path, monkeypatch, pending
):
    from test_owner_work import PLAN, finish, respond

    from ely.core.llm import Reply
    from modules.agent.goals.recovery import Recovery

    cfg = configure_work(tmp_path, monkeypatch)
    scope = "telegram:72"
    with closing(App(cfg)) as app, closing(Conversations(app)) as initial:
        work = app.registry.plugins["goals"].instance.work
        client = Transport(
            initial, "telegram", {"users": [72, 73]}, "fixture", lambda *a: None
        )

        def start(chat):
            session = client.inbox.work_session(chat.split(":")[1])
            key = work.create(session, chat, "Check", PLAN, origin="telegram")["id"]
            return key, work.claim(key, session, chat)

        key, lease = start(scope)
        if pending:
            work.pending(key, lease, "write_file")
        foreign, untouched = start("telegram:73")

    sent, received = [], Event()

    def api(method, url, headers, data):
        assert url.endswith("Message")
        sent.append(data)
        received.set()
        return {"ok": True, "result": {"message_id": 1}}

    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        goals = app.registry.plugins["goals"].instance
        recovery = Recovery(goals)
        seen = respond(app, monkeypatch, PLAN, [Reply(content="Read."), *finish()])
        recovery.tick()
        assert goals.work.get(key)["work_token"] == lease
        channel = Transport(chat, "telegram", {"users": [72, 73]}, "fixture", api)
        with channel.inbox.worker():
            cfg.telegram.owner_work_chat = ""
            recovery.tick()
            assert goals.work.get(key)["work_token"] == lease
            cfg.telegram.owner_work_chat = "72"
            recovery.tick()
            recovery.tick()
            assert received.wait(6)
        assert not seen
        assert len(sent) == 1 and sent[0]["chat_id"] == "72"
        if pending:
            assert "write_file" in str(sent[0])
            assert goals.work.get(key)["status"] == "blocked"
            assert goals.work.get(key)["work_pending"] == "write_file"
        else:
            assert goals.work.get(key)["status"] == "done"
        assert goals.work.get(foreign)["work_token"] == untouched


def test_unconfirmed_work_response_does_not_follow_revoked_permission(
    tmp_path, monkeypatch
):
    from test_owner_work import PLAN, finish, respond

    from ely.core.llm import Reply

    cfg = configure_work(tmp_path, monkeypatch)
    updates, sent = [message(1, 72, "Check the brief")], []

    def api(method, url, headers, data):
        if url.endswith("getUpdates"):
            return {"ok": True, "result": updates}
        if updates:
            raise OSError("no receipt")
        sent.append(data)
        return {"ok": True, "result": {"message_id": 1}}

    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        client = Transport(chat, "telegram", {"users": [72]}, "fixture", api)
        seen = respond(app, monkeypatch, PLAN, [Reply(content="Read."), *finish()])
        with pytest.raises(OSError, match="no receipt"):
            client.poll()
        assert len(seen) == 1
        updates.clear()
        cfg.telegram.owner_work_chat = ""
        client.poll()
        assert not sent
        assert not client.db.execute("SELECT 1 FROM telegram_inbox").fetchone()
        assert not client.db.execute("SELECT 1 FROM channel_pending").fetchone()


def test_force_stop_and_replay_only_unstarted_turns(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "telegram")
    started, interrupted, replied = Event(), Event(), Event()
    calls, answers = [], []

    def api(method, url, headers, data):
        answers.append(data)
        if len(answers) == 2:
            replied.set()
        return {"ok": True, "result": {"message_id": 1}}

    def make_agent(scope, **kwargs):
        def ask(text):
            calls.append((scope, text))
            if text == "slow":
                started.set()
                assert interrupted.wait(5)
                assert kwargs["should_stop"]()
            return SimpleNamespace(text="reply " + text)

        return SimpleNamespace(ask=ask, force_stop=interrupted.set, close=lambda: None)

    def make(chat):
        return Transport(chat, "telegram", {"users": [72, 73]}, "fixture", api)

    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        client = make(chat)
        client.inbox.accept(1, "72", "72", "slow", 1)
        client.inbox.accept(2, "73", "73", "keep", 2)
        client.inbox.accept(3, "72", "72", "drop", 3)
        client.inbox.accept(4, "72", "73", "/forcestop", 4)
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        monkeypatch.setattr(app, "agent", make_agent)
        client = make(chat)
        with client.inbox.worker():
            assert started.wait(4)
            client.inbox.accept(5, "72", "72", "/forcestop", 5)
            assert replied.wait(4)
        assert interrupted.is_set()
        assert calls == [("telegram:72", "slow"), ("telegram:73", "keep")]
        assert len(answers) == 2
        assert not client.db.execute("SELECT 1 FROM telegram_inbox").fetchone()


@pytest.mark.parametrize("legacy", [True, False])
def test_replacing_the_bot_does_not_resume_previous_bot_work(
    tmp_path, monkeypatch, legacy
):
    from test_owner_work import PLAN

    from modules.agent.goals.recovery import Recovery

    cfg = configure_work(tmp_path, monkeypatch)
    scope = "telegram:72"
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        channel = Transport(
            chat, "telegram", {"users": [72]}, "fixture", lambda *a: None
        )
        work = app.registry.plugins["goals"].instance.work
        session = scope if legacy else channel.inbox.work_session("72")
        key = work.create(session, scope, "Check", PLAN, origin="telegram")["id"]
        lease = work.claim(key, session, scope)
        assert lease
    cfg.telegram.token = "replacement"
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        goals = app.registry.plugins["goals"].instance
        client = Transport(
            chat, "telegram", {"users": [72]}, "replacement", lambda *a: None
        )
        with client.inbox.worker():
            Recovery(goals).tick()
            assert goals.work.get(key)["work_token"] == lease


def test_idle_worker_closes_only_inactive_telegram_agents(tmp_path, monkeypatch):
    import time

    cfg = prepare(tmp_path, monkeypatch, "telegram")
    done = Event()
    closed = []

    def session(name, seconds, busy=False):
        def close():
            closed.append(name)
            done.set()

        return SimpleNamespace(
            last_active=time.time() - seconds, busy=busy, close=close
        )

    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        transport = Transport(
            chat,
            "telegram",
            {"users": [72]},
            "fixture",
            lambda *a: pytest.fail("unexpected external request"),
        )
        chat.agents.update(
            {
                "telegram:72": session("idle", 900),
                "telegram:81": session("busy", 900, True),
                ("owner", "work"): session("recent", 1),
                "discord:72": session("other", 900),
                "default": session("default", 900),
            }
        )
        with transport.inbox.worker():
            assert done.wait(1.5)
            assert closed == ["idle"]
            assert "telegram:72" not in chat.agents
            assert len(chat.agents) == 4
        assert closed == ["idle"]
    assert closed.count("idle") == 1


@pytest.mark.parametrize("mode", ["draft", "unsupported", "off", "revoked", "timeout"])
def test_live_preview_is_bound_to_one_authenticated_request(tmp_path, monkeypatch, mode):
    from unittest.mock import Mock

    cfg = prepare(tmp_path, monkeypatch, "telegram")
    sent = []
    events = [message(1, 72, "Tell me a story")]
    answer = "Here is the finished story."
    phrase = "Over the empty bridge two shadows moved through the fog."
    bot = Mock(token="fixture")
    bot.send.return_value = {"message_id": 50}
    bot.edit.return_value = 50
    if mode == "unsupported":
        bot.draft.side_effect = RuntimeError("method not found")
    if mode == "timeout":
        bot.draft.side_effect = TimeoutError("no response")

    def api(method, url, headers, data):
        if url.endswith("getUpdates"):
            assert "stopped_message_generation" in data["allowed_updates"]
            batch, events[:] = events[:], []
            return {"ok": True, "result": batch}
        sent.append(data)
        return {"ok": True, "result": {"message_id": 1}}

    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        channel = Transport(chat, "telegram", {"users": [72, 73]}, "fixture", api)
        channel.rich.bot = bot
        channel.rich.menu.set_setting("stream", mode != "off")
        observations = []

        def make_agent(**kwargs):
            def ask(text):
                observations.append(agent.stream_text)
                if agent.stream_text:
                    emit = kwargs["on_event"]
                    emit("text_delta", {"text": phrase + "\n[ЗАПИСИ] private"})
                    emit("text_delta", {"text": phrase})
                    if mode == "revoked":
                        channel.users.discard("72")
                    emit("text_delta", {"text": phrase + " One turned back."})
                return SimpleNamespace(text=answer)

            agent = SimpleNamespace(ask=ask, force_stop=Mock(), close=lambda: None)
            return agent

        monkeypatch.setattr(app, "agent", make_agent)
        channel.poll()
        assert observations == [mode != "off"]
        if mode == "off":
            bot.draft.assert_not_called()
        elif mode == "unsupported":
            bot.draft.assert_called_once()
            bot.send.assert_called_once()
            bot.edit.assert_called_once()
            bot.delete.assert_called_once_with(72, 50)
        elif mode == "draft":
            assert bot.draft.call_count == 2
            first, last = bot.draft.call_args_list
            assert first.args[:2] == last.args[:2] and first.args[0] == 72
            assert first.args[1] > 0 and "private" not in first.args[2]
            bot.delete.assert_not_called()
        else:
            bot.draft.assert_called_once()
        if mode != "unsupported":
            bot.send.assert_not_called()
        if mode != "revoked":
            assert len(sent) == 1 and answer in str(sent[0])
        else:
            assert not sent


def test_stop_only_matches_pending_draft_in_same_private_chat(tmp_path, monkeypatch):
    from unittest.mock import Mock

    cfg = prepare(tmp_path, monkeypatch, "telegram")
    events = [message(1, 72, "Hello")]
    stopped = Mock()
    counts = []
    bot = Mock(token="fixture")

    def api(method, url, headers, data):
        if url.endswith("getUpdates"):
            batch, events[:] = events[:], []
            return {"ok": True, "result": batch}
        return {"ok": True, "result": {"message_id": 1}}

    def make_agent(**kwargs):
        def ask(text):
            kwargs["on_event"]("text_delta", {"text": "A reply being written in one authorized private chat."})
            key = bot.draft.call_args.args[1]
            for number, (room, draft) in enumerate([(73, key), (72, key+1), (72, key), (72, key)], 2):
                events.append({"update_id": number, "stopped_message_generation": {
                    "chat": {"id": room, "type": "private"}, "draft_id": draft,
                }})
                channel.poll()
                counts.append(stopped.call_count)
            return SimpleNamespace(text="Stopped")
        return SimpleNamespace(ask=ask, force_stop=stopped, close=lambda: None)

    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        channel = Transport(chat, "telegram", {"users": [72, 73]}, "fixture", api)
        channel.rich.bot = bot
        channel.inbox.background = True
        monkeypatch.setattr(app, "agent", make_agent)
        channel.poll()
        channel.inbox.drain()
        assert counts == [0, 0, 1, 1]
        assert channel.cursor() == "6"


@pytest.mark.parametrize("change", ["allowlist", "credential"])
def test_recheck_telegram_recipient_between_parts(tmp_path, monkeypatch, change):
    cfg = prepare(tmp_path, monkeypatch, "telegram")
    sent = []

    def api(method, url, headers, data):
        sent.append(data)
        if change == "allowlist":
            channel.rich.tg.allowed_chats = ["73"]
        else:
            channel.rich.bot.token = "different"
        return {"ok": True, "result": {"message_id": 1}}

    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        channel = Transport(chat, "telegram", {"users": [72, 73]}, "fixture", api)
        monkeypatch.setattr(channel.rich, "parts", lambda text: ["first", "second"])
        monkeypatch.setattr(chat, "reply", lambda *args, **kwargs: "answer")
        channel.deliver(1, "72", "72", "hello")
        assert len(sent) == 1 and "first" in str(sent)
        channel.rich.tg.allowed_chats = ["72", "73"]
        channel.rich.bot.token = "fixture"
        channel._retry_pending()
        assert len(sent) == 1


def test_rich_message_rejection_does_not_retry_after_access_revoked(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "telegram")
    calls = []

    def api(method, url, headers, data):
        calls.append(url.rsplit("/", 1)[-1])
        channel.users.clear()
        return {"ok": False, "error_code": 400} if len(calls) == 1 else {"ok": True}

    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        channel = Transport(chat, "telegram", {"users": [72]}, "fixture", api)
        monkeypatch.setattr(chat, "reply", lambda *args, **kwargs: "Ready")
        channel.deliver(1, "72", "72", "hello")
        assert calls == ["sendRichMessage"]
        assert not channel.db.execute("SELECT 1 FROM channel_pending").fetchone()
