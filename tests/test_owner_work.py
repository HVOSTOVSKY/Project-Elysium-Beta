"""Exercise work planning and resumption through installed conversation entry points."""

from contextlib import closing

import pytest
from test_workstation_port import prepare

from ely.app import App
from ely.conversation import Conversations
from ely.core.llm import Reply, ToolCall
from ely.core.work import input_metadata
from ely.kernel import Event

PLAN = {
    "kind": "work",
    "workflow": "simple",
    "code_route": "local",
    "title": "Review",
    "steps": ["Read the brief"],
    "requirements": ["Read the first page"],
    "done_when": "Brief checked",
}


def respond(app, monkeypatch, decision, replies):
    seen = []

    def classify(*args, **kwargs):
        seen.append(input_metadata())
        return decision

    monkeypatch.setattr(app.llm, "chat_json", classify)
    monkeypatch.setattr(app.llm, "count", lambda text: len(str(text)) // 3)
    monkeypatch.setattr(app.llm, "chat", lambda *a, **kw: replies.pop(0))
    return seen


def finish():
    return [
        Reply(
            tool_calls=[ToolCall("1", "goal_step_done", {"n": 1, "note": "Brief read"})]
        ),
        Reply(tool_calls=[ToolCall("2", "goal_finish", {"note": "Brief checked"})]),
        Reply(content="Done."),
    ]


def test_compact_owner_plans_and_finishes(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "verify goals")
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        goals = app.registry.plugins["goals"].instance
        seen = respond(app, monkeypatch, PLAN, [Reply(content="Read."), *finish()])
        chat.reply("default", "Check the brief", local=True)
        assert seen == [{"work_origin": "local", "recover_work_id": 0}]
        row = goals.work.current("default", "default", statuses=("done",))
        assert row and row["work_origin"] == "local"
        assert row["work_request"] == "Check the brief"
        assert not row["work_token"]
        assert input_metadata()["work_origin"] == ""
        seen = respond(app, monkeypatch, PLAN, [Reply(content="Guest chat")])
        assert chat.reply("telegram:72", "Check the brief") == "Guest chat"
        assert not seen
        assert not goals.work.current("telegram:72", "telegram:72")


def test_direct_owner_panel_accepts_resume_note(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "verify goals local_web")
    with closing(App(cfg)) as app:
        goals = app.registry.plugins["goals"].instance
        respond(app, monkeypatch, PLAN, [])
        attrs = {
            "session": "web-local",
            "scope": "web:local",
            "role": "admin",
            "text": "Read the brief",
            "turn_id": "working",
        }
        event = Event("turn.start", attrs)
        goals.prepare_execution(event)
        key = event.get("work_id")
        assert key
        payload = dict(attrs, work_id=key, text="Continue as planned")
        goals.received_execution(Event("work.received", payload))
        respond(app, monkeypatch, {"kind": "resume"}, [])
        goals.amend_execution(Event("work.note", payload))
        row = goals.work.get(key)
        assert not row["work_unread"]
        assert row["status"] == "active"
        assert payload["text"] in row["work_request"]
        assert not goals._work_eligible(dict(attrs, role="guest"))
        assert not goals._work_eligible(dict(attrs, scope="tg:72"))
        assert not goals._work_eligible(dict(attrs, work_origin="telegram"))
        assert not goals._work_eligible(dict(attrs, recover_work_id=key))
        app.registry.plugins["local_web"].instance.role = "guest"
        assert not goals._work_eligible(attrs)


def test_explicit_named_executor_survives_restart(tmp_path, monkeypatch):
    import json

    from ely.kernel.config import ModelProfile

    cfg = prepare(tmp_path, monkeypatch, "verify goals local_web router sandbox models")
    cfg.router["coder_profile"] = "atlas_wave"
    cfg.profiles["atlas_wave"] = ModelProfile(alias="atlas_wave")
    for request, decision, expected in (
        (
            "Сделай HTML-презентацию, используя Atlas Wave",
            dict(PLAN, workflow="presentation"),
            "explicit",
        ),
        ("Продолжай", {"kind": "resume"}, "explicit"),
        ("Без Atlas", {"kind": "resume"}, "local"),
        ("Продолжай", {"kind": "resume"}, "local"),
    ):
        with closing(App(cfg)) as app:
            plugin = app.registry.plugins["goals"].instance
            respond(app, monkeypatch, decision, [])
            event = Event(
                "turn.start",
                {
                    "session": "web-local",
                    "scope": "web:local",
                    "role": "admin",
                    "text": request,
                    "work_origin": "web",
                    "turn_id": "run",
                },
            )
            plugin.prepare_execution(event)
            row = plugin.work.get(event.get("work_id"))
            assert json.loads(row["work_quality"])["code_route"] == expected
            assert ("delegate_to_coder" in event.get("text")) == (
                expected == "explicit"
            )
            assert plugin.work.release(row["id"], row["work_token"], "paused")


def test_queued_notes_acknowledged_individually(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "verify goals local_web")
    with closing(App(cfg)) as app:
        goals = app.registry.plugins["goals"].instance
        respond(app, monkeypatch, PLAN, [])
        attrs = {
            "session": "web-local",
            "scope": "web:local",
            "role": "admin",
            "work_origin": "web",
            "turn_id": "working",
            "text": "Read the brief",
        }
        event = Event("turn.start", attrs)
        goals.prepare_execution(event)
        key = event.get("work_id")
        first = dict(attrs, work_id=key, text="Continue")
        second = dict(attrs, work_id=key, text="Include the summary")
        for message in (first, second):
            goals.received_execution(Event("work.received", message))
        calls = respond(app, monkeypatch, {"kind": "resume"}, [])
        goals.amend_execution(Event("work.note", dict(first, scope="web:guest")))
        assert not calls
        goals.amend_execution(Event("work.note", first))
        assert goals.work.get(key)["work_unread"].strip() == second["text"]
        goals.amend_execution(Event("work.note", second))
        assert not goals.work.get(key)["work_unread"]


def test_restart_compact_work_never_routes_to_another_channel(tmp_path, monkeypatch):
    from modules.agent.goals.recovery import Recovery

    cfg = prepare(tmp_path, monkeypatch, "verify goals")
    for pending in ("", "write_file"):
        with closing(App(cfg)) as app:
            goals = app.registry.plugins["goals"].instance
            work = goals.work
            key = work.create("default", "default", "Check", PLAN, origin="local")["id"]
            token = work.claim(key, "default", "default")
            assert token
            if pending:
                work.pending(key, token, pending)
        with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
            goals = app.registry.plugins["goals"].instance
            recovery = Recovery(goals)

            def unexpected(row):
                raise AssertionError("wrong destination")

            monkeypatch.setattr(recovery, "route", unexpected)
            recovery.tick()
            recovery.tick()
            row = goals.work.get(key)
            assert not row["work_token"]
            assert row["status"] == ("blocked" if pending else "paused")
            if not pending:
                respond(app, monkeypatch, {"kind": "resume"}, finish())
                chat.reply("default", "Resume", local=True)
                assert goals.work.get(key)["status"] == "done"
            else:
                assert row["work_pending"] == pending


def test_legacy_local_recovery_checks_owner_before_assigning_origin(
    tmp_path, monkeypatch
):
    from modules.agent.goals.recovery import Recovery

    cfg = prepare(tmp_path, monkeypatch, "verify goals local_web")
    with closing(App(cfg)) as app:
        goals = app.registry.plugins["goals"].instance
        web = app.registry.plugins["local_web"].instance
        work = goals.work
        key = work.create("web-local", "web:local", "Check", PLAN)["id"]
        token = work.claim(key, "web-local", "web:local")
        foreign = work.create("web-local", "tg:99", "Other", PLAN)["id"]
        work.claim(foreign, "web-local", "tg:99")
        recovery = Recovery(goals)
        jobs = []
        monkeypatch.setattr(
            web,
            "chat_send",
            lambda text, recover_work_id: jobs.append(recover_work_id) or {},
        )
        monkeypatch.setattr(web, "role", "guest")
        recovery.tick()
        assert not jobs and work.get(key)["work_token"] == token
        assert not work.get(key)["work_origin"]
        monkeypatch.setattr(web, "role", "admin")
        recovery.tick()
        recovery.tick()
        assert jobs == [key]
        assert work.get(key)["work_origin"] == "web"
        assert not work.get(foreign)["work_origin"]
        assert work.get(foreign)["work_token"]


@pytest.mark.parametrize("pending", [
    "write_file",
    '{"tool":"write_file","args":{"content":"private message"},"result":"private result"}',
])
def test_legacy_local_recovery_keeps_pending_action_and_blocks_replay(
    tmp_path, monkeypatch, pending
):
    from modules.agent.goals.recovery import Recovery

    cfg = prepare(tmp_path, monkeypatch, "verify goals local_web")
    with closing(App(cfg)) as app:
        goals = app.registry.plugins["goals"].instance
        work = goals.work
        key = work.create("web-local", "web:local", "Check", PLAN)["id"]
        token = work.claim(key, "web-local", "web:local")
        work.pending(key, token, pending)
        recovery = Recovery(goals)
        monkeypatch.setattr(
            recovery, "route", lambda row: pytest.fail("automatic replay")
        )
        recovery.tick()
        recovery.tick()
        row = work.get(key)
        assert row["status"] == "blocked" and row["work_pending"] == pending
        assert not row["work_token"]
        messages = app.store.transcript("web-local")
        assert sum("write_file" in m["content"] for m in messages) == 1
        assert "private" not in row["note"]
        assert all("private" not in m["content"] for m in messages)
