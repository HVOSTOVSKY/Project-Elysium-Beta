"""Exercise tool discovery through the installed callable and the session bus."""

import struct
from contextlib import closing
from pathlib import Path
from shutil import copytree
from types import SimpleNamespace as NS

import pytest

from ely.app import App
from ely.core.scope import reset_role, reset_session, set_role, set_session
from ely.kernel import Config


@pytest.fixture(params=[False, True], ids=["toolbox", "standard"])
def profile(request, tmp_path):
    names = ["modules/agent/toolbox", "plugins/models"]
    if request.param:
        names.append("plugins/router")
    for source in names:
        copytree(source, tmp_path / "plugins" / Path(source).name)
    with closing(App(Config.load(tmp_path / "ely.toml"))) as app:
        assert "tool_search" in app.registry.tools
        assert "model_roles" in app.registry.tools
        if request.param:
            assert app.registry.plugins["router"].instance
        yield app


def test_search_activates_only_the_requesting_session(profile):
    with (
        closing(profile.agent(session_id="first")) as a,
        closing(profile.agent(session_id="other")) as b,
    ):
        find = profile.registry.tools["tool_search"].fn
        assert "model_roles" not in a.active | b.active
        assert "models" in find("")
        assert "model_roles" in find("model_roles")
        assert "model_roles" not in a.active | b.active
        token = set_session("first")
        try:
            assert "model_roles" in find("model_roles", limit=1)
        finally:
            reset_session(token)
        assert "model_roles" in a.active and "model_roles" not in b.active


def test_search_respects_role_and_hidden_tools(profile, monkeypatch):
    calls = []
    plugin = profile.registry.plugins["toolbox"].instance
    monkeypatch.setattr(plugin, "_mcp_discover", calls.append)
    find = profile.registry.tools["tool_search"].fn
    token = set_role("guest")
    try:
        assert "model_roles" not in find("model_roles")
        assert "models" not in find("")
        assert not calls
    finally:
        reset_role(token)
    profile.bus.on(
        "tools.hidden", lambda e: e.data["names"].append("model_roles"), owner="fixture"
    )
    assert "model_roles" not in find("model_roles")
    assert "model_roles" not in find("zznomatch")
    assert calls


def test_search_finds_semantic_match_and_discovers_mcp_once(profile, monkeypatch):
    calls = []
    vectors = []

    class Embedder:
        def alive(self):
            return True

        def embed(self, texts, **kwargs):
            vectors.append(texts)
            return [
                struct.pack("<ff", 1, 0)
                if text == "quasar" or "model_roles" in text
                else struct.pack("<ff", 0, 1)
                for text in texts
            ]

    entries = profile.registry.plugins
    monkeypatch.setitem(
        entries, "memory", NS(instance=NS(embedder=Embedder()), status="loaded")
    )
    monkeypatch.setitem(
        entries, "mcp", NS(instance=NS(discover=calls.append), status="loaded")
    )
    find = profile.registry.tools["tool_search"].fn
    try:
        for _ in range(2):
            assert "model_roles" in find("quasar", limit=1)
        assert calls == ["quasar"]
        assert len(vectors) == 2
    finally:
        for key in ("mcp", "memory"):
            entries.pop(key)


def test_activation_checks_both_scope_and_session(profile):
    with closing(profile.agent(session_id="shared", scope="two")) as agent:
        profile.bus.emit(
            "tools.activate", session="shared", scope="one", names=["model_roles"]
        )
        assert "model_roles" not in agent.active
        profile.bus.emit(
            "tools.activate", session="shared", scope="two", names=["model_roles"]
        )
        assert "model_roles" in agent.active


def test_search_recovers_when_mcp_or_embedding_service_fails(profile, monkeypatch):
    def offline(*a, **kw):
        raise OSError("test offline")

    entries = profile.registry.plugins
    monkeypatch.setitem(
        entries, "memory", NS(instance=NS(embedder=NS(alive=offline)), status="loaded")
    )
    monkeypatch.setitem(
        entries, "mcp", NS(instance=NS(discover=offline), status="loaded")
    )
    find = profile.registry.tools["tool_search"].fn
    try:
        assert "model_roles" in find("zznomatch")
        assert "model_roles" in find("model_roles")
        assert "model_roles" in find("models")
    finally:
        for key in ("mcp", "memory"):
            entries.pop(key)
