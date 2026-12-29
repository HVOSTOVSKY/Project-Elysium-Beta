"""Check assignment context, user-visible history and memory across owner channels."""

from contextlib import closing
from unittest.mock import Mock

import pytest
from test_owner_work import PLAN, finish, respond
from test_telegram_shared_history import ask, history
from test_workstation_port import prepare

from ely.app import App
from ely.channels import Transport
from ely.conversation import Conversations
from ely.core.llm import Reply


def settings(root, monkeypatch, *, memory=False):
    cfg = prepare(
        root,
        monkeypatch,
        "local_web telegram verify goals" + (" memory" if memory else ""),
    )
    cfg.telegram.enabled = True
    cfg.telegram.admin_chats = ["72", "73"]
    cfg.telegram.owner_work_chat = "72"
    return cfg


def transport(chat):
    def wire(method, url, headers, data):
        return {
            "ok": True,
            "result": {"message_id": 51, "chat": {"id": data["chat_id"]}},
        }

    return Transport(
        chat, "telegram", {"users": [72, 73]}, "fixture", Mock(side_effect=wire)
    )


@pytest.mark.parametrize("origin", ["panel", "telegram"])
def test_planner_uses_visible_conversation(tmp_path, monkeypatch, origin):
    cfg = settings(tmp_path, monkeypatch)
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        panel = app.registry.channels["local_web"]
        client = transport(chat)
        contexts = {}

        def decide(messages, *args, **kwargs):
            import json

            request = json.loads(messages[-1]["content"])["request"]
            contexts[request] = [m["content"] for m in messages[1:-1]]
            return {"kind": "chat"}

        respond(app, monkeypatch, PLAN, [Reply(content="Noted.") for _ in range(10)])
        monkeypatch.setattr(app.llm, "chat_json", decide)
        panel.chat("desk-private")
        ask(client, 1, "bot-private")
        ask(client, 2, "another-account", "73")
        assert panel.set_unified(True)["unified"]
        panel.chat("shared-start")
        assert history(panel) == ["shared-start", "Noted."]
        if origin == "panel":
            panel.chat("shared-next")
        else:
            ask(client, 3, "shared-next")
        assert contexts["shared-next"] == ["shared-start", "Noted."]
        assert contexts["shared-start"] == []
        panel.chat_reset()
        if origin == "panel":
            panel.chat("after-reset")
        else:
            ask(client, 4, "after-reset")
        assert contexts["after-reset"] == []
        assert not panel.set_unified(False)["unified"]
        panel.chat("desk-return")
        ask(client, 5, "bot-return")
        assert contexts["desk-return"] == ["desk-private", "Noted."]
        assert contexts["bot-return"] == ["bot-private", "Noted."]
        assert "another-account" not in contexts


def test_assignment_memory_survives_restart(tmp_path, monkeypatch):
    cfg = settings(tmp_path, monkeypatch, memory=True)
    scope = "telegram:72"
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        client = transport(chat)
        session = client.inbox.work_session("72")
        seen = respond(app, monkeypatch, PLAN, [Reply(content="Read."), *finish()])
        ask(client, 1, "Check the amber brief")
        assert len(seen) == 1
        assert app.registry.plugins["goals"].instance.work.current(
            session, scope, statuses=("done",)
        )
        respond(app, monkeypatch, PLAN, [Reply(content="Blue receipt")])
        ask(client, 2, "Other account cobalt", room="73")
        assert len(client.call.call_args_list) == 2
        assert "Done." in str(client.call.call_args_list[0]) and "Done." not in str(
            client.call.call_args_list[1]
        )
    with closing(App(cfg)) as app:
        rows = app.store.transcript(session, scope=scope)
        assert [r["content"] for r in rows if r["role"] == "user"] == [
            "Check the amber brief"
        ]
        assert sum(r["content"] == "Done." for r in rows) == 1
        memory = app.registry.plugins["memory"].instance
        summaries = []
        monkeypatch.setattr(
            memory,
            "_ask_model",
            lambda text: summaries.append(text) or {"summary": text},
        )
        memory.memory_digest(session)
        assert (
            len(summaries) == 1
            and "amber" in summaries[0]
            and "cobalt" not in summaries[0]
        )
        assert summaries[0].count("Done.") == 1
        assert not app.store.episodes(scope="telegram:73")
        assert not app.store.search("amber", scope="telegram:73")
    with closing(App(cfg)) as app:
        memory = app.registry.plugins["memory"].instance
        monkeypatch.setattr(
            memory,
            "_ask_model",
            lambda text: pytest.fail("assignment was already summarized"),
        )
        memory.memory_digest(session)
        assert len(app.store.episodes(scope=scope)) == 1


def test_recovery_notice_stays_in_original_history(tmp_path, monkeypatch):
    from modules.agent.goals.recovery import Recovery

    cfg = settings(tmp_path, monkeypatch)
    with closing(App(cfg)) as app:
        panel = app.registry.channels["local_web"]
        respond(app, monkeypatch, {"kind": "chat"}, [Reply(content="Private")])
        panel.chat("private-topic")
        assert panel.set_unified(True)["unified"]
        goals = app.registry.plugins["goals"].instance
        scope = panel.owner_scope()
        key = goals.work.create("web-local", scope, "Check", PLAN, origin="web")["id"]
        token = goals.work.claim(key, "web-local", scope)
        goals.work.pending(key, token, "write_file")
    with closing(App(cfg)) as app:
        panel = app.registry.channels["local_web"]
        goals = app.registry.plugins["goals"].instance
        recovery = Recovery(goals)
        recovery.tick()
        recovery.tick()
        assert goals.work.get(key)["status"] == "blocked"
        assert sum("write_file" in text for text in history(panel)) == 1
        panel.set_unified(False)
        assert history(panel) == ["private-topic", "Private"]


def test_old_recovery_does_not_block_updated_work(tmp_path, monkeypatch):
    from modules.agent.goals.recovery import Recovery

    with closing(App(settings(tmp_path, monkeypatch))) as app:
        goals = app.registry.plugins["goals"].instance
        work = goals.work
        key = work.create("web-local", "web:local", "Check", PLAN, origin="web")["id"]
        token = work.claim(key, "web-local", "web:local")
        work.pending(key, token, "write_file")
        recovery = Recovery(goals)
        stale = work.get(key)
        work.pending(key, token, "")
        recovery.block_pending(stale)
        assert work.get(key)["status"] == "active"
        assert not app.store.transcript("web-local")


def test_resume_instruction_stays_out_of_mirror(tmp_path, monkeypatch):
    from test_workstation_port import wait_for_web_reply

    from modules.agent.goals.recovery import Recovery

    cfg = settings(tmp_path, monkeypatch)
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        panel = app.registry.channels["local_web"]
        tg = transport(chat).rich
        monkeypatch.setattr(tg.bot, "send", Mock(return_value={"message_id": 91}))
        assert panel.set_unified(True)["unified"]
        goals = app.registry.plugins["goals"].instance
        row = goals.work.create(
            "web-local", panel.owner_scope(), "Check", PLAN, origin="web"
        )
        seen = respond(app, monkeypatch, PLAN, finish())
        assert Recovery(goals).route(row)
        job = next(iter(panel._jobs))
        result = wait_for_web_reply(panel, job)
        assert not seen and goals.work.get(row["id"])["status"] == "done"
        assert [c.args for c in tg.bot.send.call_args_list] == [(72, "Done.")]
        assert history(panel) == ["Done."]
        assert not result.get("question")


def test_direct_digest_once_across_restart(tmp_path, monkeypatch):
    cfg = settings(tmp_path, monkeypatch, memory=True)
    with closing(App(cfg)) as app:
        app.store.open_session("default")
        for role, text in [
            ("user", "Do the work"),
            ("assistant", "Read."),
            ("assistant", "Done."),
        ]:
            app.store.log("default", role, text)
        memory = app.registry.plugins["memory"].instance
        monkeypatch.setattr(memory, "_ask_model", lambda text: {"summary": text})
        memory.memory_digest("default")
        assert len(app.store.episodes(scope="default")) == 1
    with closing(App(cfg)) as app:
        memory = app.registry.plugins["memory"].instance
        monkeypatch.setattr(memory, "_ask_model", lambda text: {"summary": text})
        memory.memory_digest("default")
        assert len(app.store.episodes(scope="default")) == 1


def test_competing_summary_and_new_turn_are_not_lost(tmp_path, monkeypatch):
    cfg = settings(tmp_path, monkeypatch, memory=True)
    with closing(App(cfg)) as app:
        memory = app.registry.plugins["memory"].instance
        app.store.open_session("default")
        for word in ("first", "second", "third"):
            app.store.log("default", "user", word)

        def summarize(text):
            monkeypatch.setattr(memory, "_ask_model", lambda newer: {"summary": newer})
            app.store.log("default", "assistant", "winner")
            memory.memory_digest("default")
            app.store.log("default", "user", "future")
            return {"summary": "obsolete"}

        monkeypatch.setattr(memory, "_ask_model", summarize)
        memory.memory_digest("default")
        (record,) = app.store.episodes(scope="default")
        assert "winner" in record["summary"] and "future" not in record["summary"]
        rows = app.store.transcript("default")
        assert memory._digest_mark("default") == rows[-2]["id"]


def test_failed_episode_does_not_advance_checkpoint(tmp_path, monkeypatch):
    cfg = settings(tmp_path, monkeypatch, memory=True)
    with closing(App(cfg)) as app:
        memory = app.registry.plugins["memory"].instance
        app.store.open_session("default")
        for word in ("requested", "checked", "complete"):
            app.store.log("default", "user", word)
        add = app.store.add_episode

        def fail(*args, **kwargs):
            add(*args, **kwargs)
            raise OSError("interrupted")

        monkeypatch.setattr(memory, "_ask_model", lambda text: {"summary": text})
        monkeypatch.setattr(app.store, "add_episode", fail)
        with pytest.raises(OSError):
            memory.memory_digest("default")
        assert not app.store.episodes(scope="default")
        assert memory._digest_mark("default") == 0
        monkeypatch.setattr(app.store, "add_episode", add)
        memory.memory_digest("default")
        assert len(app.store.episodes(scope="default")) == 1


def test_long_conversation_is_digested_in_complete_batches(tmp_path, monkeypatch):
    cfg = settings(tmp_path, monkeypatch, memory=True)
    with closing(App(cfg)) as app:
        memory = app.registry.plugins["memory"].instance
        app.store.open_session("default")
        for n in range(46):
            app.store.log("default", "user", f"turn{n:03d} " + "x" * 780)
        app.store.log("default", "assistant", "Verified final result.")
        windows = []
        monkeypatch.setattr(
            memory,
            "_ask_model",
            lambda text: windows.append(text) or {"summary": text[:80]},
        )
        for _ in range(7):
            memory.memory_digest("default")
        assert all(len(w) <= 12000 for w in windows)
        assert sum(w.count("Verified final result.") for w in windows) == 1
        for n in range(46):
            assert sum(w.count(f"turn{n:03d}") for w in windows) == 1


@pytest.mark.parametrize("language", ["en", "ru", "ja", "zh"])
def test_digest_command_tracks_profile_and_retries(
    tmp_path, monkeypatch, capsys, language
):
    from types import SimpleNamespace

    from ely.cli import cmd_digest
    from ely.i18n import pack

    cfg = settings(tmp_path, monkeypatch, memory=True)
    cfg.locale = language
    with closing(App(cfg)) as app:
        memory = app.registry.plugins["memory"].instance
        app.store.open_session("default")
        for word in ("brief", "checking", "completion"):
            app.store.log("default", "user", word)
        args = SimpleNamespace(session="default", limit=1, persona=False)
        monkeypatch.setattr(memory, "_ask_model", lambda text: None)
        capsys.readouterr()
        assert cmd_digest(app, args) == 1
        labels = pack(language)["memory_digest"]
        assert capsys.readouterr().out.strip() == labels["deferred"]
        assert memory._digest_mark("default") == 0
        monkeypatch.setattr(memory, "_ask_model", lambda text: {"summary": "Done"})
        assert cmd_digest(app, args) == 0
        assert capsys.readouterr().out.strip() == labels["episode"].format(number=1)
        assert cmd_digest(app, args) == 0
        assert capsys.readouterr().out.strip() == labels["empty"]
        assert len(app.store.episodes(scope="default")) == 1


def test_incomplete_summary_keeps_the_same_batch(tmp_path, monkeypatch):
    with closing(App(settings(tmp_path, monkeypatch, memory=True))) as app:
        memory = app.registry.plugins["memory"].instance
        app.store.open_session("default")
        for word in ("requested", "checked", "result"):
            app.store.log("default", "user", word)
        for packet in (
            {},
            {"summary": None},
            {"summary": "  "},
            {"summary": ["not text"]},
        ):
            monkeypatch.setattr(memory, "_ask_model", lambda text, value=packet: value)
            memory.memory_digest("default")
            assert not app.store.episodes(scope="default")
            assert memory._digest_mark("default") == 0
        monkeypatch.setattr(memory, "_ask_model", lambda text: {"summary": text})
        memory.memory_digest("default")
        (episode,) = app.store.episodes(scope="default")
        assert "result" in episode["summary"]
