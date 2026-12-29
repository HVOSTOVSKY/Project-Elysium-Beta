"""A shared session id alone cannot identify a running agent or research turn."""

from contextlib import closing
from types import SimpleNamespace

import pytest

from ely.app import App
from ely.core.scope import reset_scope, reset_session, set_scope, set_session
from ely.kernel import Config, Event
from modules.integrations.research.plugin import ResearchPlugin


@pytest.fixture
def profile(tmp_path):
    cfg = Config.load(tmp_path / "ely.toml")
    cfg.plugins.dirs = []
    with closing(App(cfg)) as app:
        app.registry.tools["web_fetch"] = SimpleNamespace(name="web_fetch", core=False)
        yield app


@pytest.fixture
def research(profile, monkeypatch):
    plug = ResearchPlugin()
    plug.setup(profile.ctx)
    monkeypatch.setattr(plug, "_web", lambda: object())
    return plug


@pytest.mark.parametrize("scope", ["alpha", "beta"])
def test_close_removes_only_its_own_listeners(profile, scope):
    before = profile.bus.listeners()
    with closing(profile.agent(session_id="same", scope="alpha")) as survivor:
        with closing(profile.agent(session_id="same", scope=scope)):
            pass
        profile.bus.emit("tools.activate", session="same", scope="alpha", names=["web_fetch"])
        assert "web_fetch" in survivor.active
        profile.bus.emit("tools.deactivate", session="same", scope="alpha", names=["web_fetch"])
        assert "web_fetch" not in survivor.active
        survivor.busy = True
        survivor._work_id = 7
        profile.bus.emit("work.interrupt", session="same", scope="alpha", work_id=7)
        assert survivor.abort.is_set()
    assert profile.bus.listeners() == before


def event(name, scope, **kw):
    return Event(name, {"session": "same", "scope": scope, **kw})


def test_link_activates_only_the_requesting_chat(profile, research):
    with (closing(profile.agent(session_id="same", scope="alpha")) as a,
          closing(profile.agent(session_id="same", scope="beta")) as b):
        research.hint_search(event("turn.start", "beta", text="Read https://example.invalid"))
        assert "web_fetch" in b.active
        assert "web_fetch" not in a.active


def test_unbound_link_does_not_activate_other_sessions(profile, research):
    with closing(profile.agent(session_id="same", scope="alpha")) as agent:
        research.hint_search(Event("turn.start", {"scope": "alpha", "text": "Read https://example.invalid"}))
        assert "web_fetch" not in agent.active


def test_other_chat_cannot_supply_research_or_reset_a_pending_request(research):
    def denied(scope):
        e = event("tool.pre", scope, tool="write_file")
        research.research_gate(e)
        return e.cancelled

    for scope in ("alpha", "beta"):
        research.hint_search(event("turn.start", scope, text="Собери HTML-презентацию", work_id=1))
        assert denied(scope)
    research.note_search(event("tool.post", "alpha", tool="research", ok=True))
    s = set_scope("alpha")
    t = set_session("same")
    try:
        research.research_blueprint("Use three sections and present the sources with the conclusions.")
    finally:
        reset_session(t)
        reset_scope(s)
    assert not denied("alpha")
    assert denied("beta")
    research.forget_turn(event("turn.end", "alpha"))
    assert denied("beta")
    research.forget_turn(event("turn.end", "beta"))
    assert not denied("beta")


def test_project_handoff_is_local_to_requesting_scope(profile, monkeypatch):
    from modules.agent.goals import execution

    job = execution.ExecutionMixin()
    job.ctx = profile.ctx
    job.work = object()
    monkeypatch.setattr(execution, "project_route", lambda *_args, **_kwargs: {
        "workflow": "engineering", "code_route": "implementation",
    })
    tool = "delegate_to_coder"
    monkeypatch.setitem(profile.registry.tools, tool, SimpleNamespace(name=tool, core=False))
    job.app = SimpleNamespace(clients={"code": object()}, registry=SimpleNamespace(
        tools=profile.registry.tools, services={},
        plugins={"sandbox": SimpleNamespace(instance=object())},
    ))
    with (closing(profile.agent(session_id="same", scope="alpha")) as a,
          closing(profile.agent(session_id="same", scope="beta")) as b):
        job._route_project(Event("work.note", {"scope": "alpha", "text": "Continue"}), 1)
        assert tool not in a.active
        job._route_project(event("work.note", "beta", text="Continue"), 1)
        assert tool in b.active
        assert tool not in a.active
