"""The provider should see the same tool names in instructions and function schemas."""

from contextlib import closing

import pytest
from test_workstation_port import prepare

from ely.app import App
from ely.core.llm import Reply, ToolCall
from ely.i18n import pack


@pytest.fixture()
def standard(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "toolbox models router memory skills gm")
    with closing(App(cfg)) as app:
        calls = []

        def model(messages, tools=None, **kwargs):
            if "test prompt" in str(messages):
                calls.append(
                    (
                        messages[0]["content"],
                        {item["function"]["name"] for item in tools or []},
                    )
                )
                if (
                    messages[-1].get("content")
                    and "trigger discovery" in str(messages[-1]["content"])
                    and len(calls) == 1
                ):
                    return Reply(
                        tool_calls=[
                            ToolCall("lookup", "tool_search", {"query": "model_roles"})
                        ],
                        finish="tool_calls",
                    )
            return Reply(content="В гавани спокойно.", finish="stop")

        monkeypatch.setattr(app.llm, "chat", model)
        monkeypatch.setattr(app.llm, "count", lambda text: len(text) // 3)
        yield app, calls


def assert_offers(calls, lang="ru"):
    assert calls
    labels = pack(lang)["prompt"]
    prefix = labels["tools"] + " · "
    for system, offered in calls:
        rows = [
            line[len(prefix) :]
            for line in system.splitlines()
            if line.startswith(prefix)
        ]
        assert rows == ([", ".join(sorted(offered))] if offered else [])
        if not offered:
            assert labels["no_tools"] in system
        if "skill_load" not in offered:
            assert "private-bell" not in system


@pytest.mark.parametrize(
    "session,allowed",
    [
        ("will-diary-note", None),
        ("will-study-case", None),
        ("profile", {"recall"}),
        ("empty", set()),
    ],
)
def test_session_limited_instructions_and_warmup(standard, session, allowed):
    app, calls = standard
    app.registry.plugins["skills"].instance.create(
        "private-bell", "Sample notes", "Reference guide", tags="freshly baked"
    )
    with closing(app.agent(session_id=session)) as agent:
        agent.tool_allowlist = allowed
        agent.ask("test prompt")
        assert_offers(calls)
        calls.clear()
        agent.tool_allowlist = set()
        agent.warm()
        assert_offers(calls)
        assert not calls[-1][1]


def test_game_questions_never_advertise_tools(standard):
    app, calls = standard
    gm = app.registry.plugins["gm"].instance
    gm.gm_create("bay", "Harbour", "Find key", "Iris")
    gm.ask_party("bay", "test prompt")
    assert_offers(calls)
    assert not calls[0][1]


def test_discovery_updates_only_the_next_request(standard):
    app, calls = standard
    with closing(app.agent(session_id="trial")) as agent:
        agent.ask("test prompt trigger discovery")
        assert (
            len(calls) >= 2
            and "model_roles" not in calls[0][1]
            and "model_roles" in calls[1][1]
        )
        assert_offers(calls)


@pytest.mark.parametrize(
    "locale,answer",
    [
        ("en", "The harbour is quiet."),
        ("en", "I will take you to the harbour."),
        ("zh", "码头很安静。招牌上写着 The Blue Lantern。"),
        ("ja", "港は静かです。看板には The Blue Lantern とあります。"),
        ("ru", "В гавани спокойно."),
    ],
)
def test_game_answer_survives_filter(tmp_path, monkeypatch, locale, answer):
    cfg = prepare(tmp_path, monkeypatch, "gm")
    cfg.locale = locale
    with closing(App(cfg)) as app:
        gm = app.registry.plugins["gm"].instance
        gm.gm_create("bay", "Harbour", "Find key", "Iris")
        calls = []

        def model(messages, tools=None, **kwargs):
            calls.append(tools)
            return Reply(content=answer, finish="stop")

        monkeypatch.setattr(app.llm, "chat", model)
        monkeypatch.setattr(app.llm, "count", lambda text: len(text) // 3)
        result = gm.ask_party("bay", "What do you see?")
        assert result.get("narration") == answer, result
        assert len(calls) == 1 and not calls[0]
        assert gm.db.execute("SELECT answer FROM gm_dialogue").fetchone()[0] == answer


def test_game_preview_drops_notes_and_unfinished_line():
    from ely.core.thought_leak import game_preview

    text = "<think>hidden</think>Draft: notes\nThe harbour is quiet.\nUnfinished"
    assert game_preview(text, russian=False) == "The harbour is quiet."
    assert game_preview("Draft: notes\nНа пристани тихо.\n") == "На пристани тихо."


def test_empty_retry_is_not_saved_as_game_dialogue(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm")
    cfg.locale = "en"
    with closing(App(cfg)) as app:
        gm = app.registry.plugins["gm"].instance
        gm.gm_create("bay", "Harbour", "Find key", "Iris")
        calls = []

        def model(messages, **kwargs):
            calls.append(kwargs)
            return Reply(content="<think>internal only</think>", finish="stop")

        monkeypatch.setattr(app.llm, "chat", model)
        monkeypatch.setattr(app.llm, "count", lambda text: len(text) // 3)
        assert gm.ask_party("bay", "What do you see?") == {"error": "offline"}
        assert len(calls) == 2 and calls[-1]["thinking"] is False
        assert not gm.db.execute("SELECT answer FROM gm_dialogue").fetchall()
