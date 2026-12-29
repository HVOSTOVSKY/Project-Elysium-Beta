"""A short recovery pass must not invent why the previous answer ended."""

import time
from contextlib import closing
from unittest.mock import Mock

import pytest

from ely.app import App
from ely.core.llm import LLMError, Reply, ToolCall
from ely.i18n import pack
from ely.kernel import Config


@pytest.fixture
def assistant(tmp_path, monkeypatch):
    def open_agent(locale):
        monkeypatch.setenv("ELY_LOCALE", locale)
        path = tmp_path / "ely.toml"
        path.write_text(f'locale="{locale}"\n[plugins]\ndirs=[]\n', encoding="utf-8")
        app = App(Config.load(path))
        monkeypatch.setattr(app.llm, "count", lambda text: len(text) // 3)
        return app

    return open_agent


def unfinished(finish="length", content=""):
    return Reply(content=content, reasoning="private draft", finish=finish)


@pytest.mark.parametrize("language", ["ru", "en", "zh", "ja"])
@pytest.mark.parametrize(
    "finish,notice",
    [
        ("length", "retry"),
        ("", "interrupted"),
        ("timeout", "timeout"),
        ("stop", "error"),
        ("error", "error"),
    ],
)
def test_recovery_reports_only_the_final_reason(assistant, language, finish, notice):
    with closing(assistant(language)) as app, closing(app.agent()) as agent:
        app.llm.chat = Mock(side_effect=[unfinished(), unfinished(finish)])
        result = agent.ask("Test")
        assert app.llm.chat.call_count == 2
        assert result.text == pack(language)["ui"][notice]
        assert agent.messages[-1]["content"] == result.text
        assert "private draft" not in str(agent.messages)


def test_budget_exhausted_by_retry(assistant):
    with closing(assistant("en")) as app, closing(app.agent()) as agent:
        app.llm.chat = Mock(side_effect=[unfinished(), LLMError("deadline exceeded")])
        result = agent.ask("Test")
        assert result.text == pack("en")["ui"]["timeout"]
        assert app.llm.chat.call_count == 2


def test_unknown_transport_failure_does_not_blame_length(assistant):
    with closing(assistant("en")) as app, closing(app.agent()) as agent:
        app.llm.chat = Mock(side_effect=[unfinished(), LLMError("server unavailable")])
        result = agent.ask("Test")
        assert result.text == pack("en")["ui"]["error"]
        assert app.llm.chat.call_count == 2


def test_retry_with_whitespace_in_place_of_an_answer(assistant):
    with closing(assistant("en")) as app, closing(app.agent()) as agent:
        answer = Reply(content="After the rain.", finish="stop")
        app.llm.chat = Mock(side_effect=[unfinished(content=" \n "), answer])
        turn = agent.ask("Test")
        assert turn.text == answer.content
        assert app.llm.chat.call_count == 2
        assert app.llm.chat.call_args.kwargs["tool_choice"] == "none"


def test_retry_accepts_only_text(assistant):
    with closing(assistant("en")) as app, closing(app.agent()) as agent:
        agent._turn_deadline = time.monotonic() + 60
        retry = Reply(tool_calls=[ToolCall("t", "example", {})], finish="tool_calls")
        app.llm.chat = Mock(return_value=retry)
        result = agent._without_thoughts(unfinished(), [], [], None)
        assert app.llm.chat.call_args.kwargs["tool_choice"] == "none"
        assert not result.wants_tools and not result.content


def test_explicit_cancel_does_not_start_recovery(assistant):
    with closing(assistant("en")) as app, closing(app.agent()) as agent:

        def cancelled(*args, **kwargs):
            agent.abort.set()
            return unfinished()

        app.llm.chat = Mock(side_effect=cancelled)
        result = agent.ask("Test")
        assert result.text == pack("en")["ui"]["stopped"]
        assert app.llm.chat.call_count == 1


@pytest.mark.parametrize("stream", [True, False])
@pytest.mark.parametrize("kind", ["expired", "cancelled"])
def test_no_network_request_after_budget_or_cancel(
    assistant, monkeypatch, stream, kind
):
    import threading

    def unexpected(*args, **kwargs):
        pytest.fail("request started with no remaining budget")

    with closing(assistant("en")) as app:
        monkeypatch.setattr("ely.core.llm.post_stream", unexpected)
        monkeypatch.setattr("ely.core.llm.post_json", unexpected)
        abort = threading.Event()
        if kind == "cancelled":
            abort.set()
        deadline = time.monotonic() + (10 if abort.is_set() else -1)
        with pytest.raises(LLMError) as caught:
            app.llm.chat(
                [{"role": "user", "content": "test"}],
                deadline=deadline,
                abort=abort,
                on_delta=Mock() if stream else None,
            )
        if kind == "expired":
            assert "deadline" in str(caught.value).lower()


@pytest.mark.parametrize("choice", ["none", "auto"])
@pytest.mark.parametrize("explicit", [True, False])
def test_provider_obeys_text_only_choice(assistant, monkeypatch, choice, explicit):
    with closing(assistant("en")) as app:
        message = {"content": 'example(query="mail")'}
        if explicit:
            message = {
                "content": "",
                "tool_calls": [
                    {
                        "id": "t",
                        "type": "function",
                        "function": {
                            "name": "example",
                            "arguments": '{"query":"mail"}',
                        },
                    }
                ],
            }
        post = Mock(
            return_value={"choices": [{"message": message, "finish_reason": "stop"}]}
        )
        monkeypatch.setattr("ely.core.llm.post_json", post)
        tools = [
            {"type": "function", "function": {"name": "example", "parameters": {}}}
        ]
        result = app.llm.chat(
            [{"role": "user", "content": "test"}], tools=tools, tool_choice=choice
        )
        assert result.wants_tools is (choice == "auto")
        assert not result.content


def test_short_turn_never_gets_an_extended_deadline(assistant, monkeypatch):
    with closing(assistant("en")) as app, closing(app.agent()) as agent:
        monkeypatch.setattr(app.cfg.agent, "turn_timeout", 3)
        app.llm.preset_body = Mock(return_value={"thinking": True})
        app.llm.chat = Mock(return_value=Reply(content="OK", finish="stop"))
        agent.ask("Test")
        assert app.llm.chat.call_args.kwargs["deadline"] <= agent._turn_deadline


@pytest.mark.parametrize("protocol", ["native", "compatible", "anthropic"])
@pytest.mark.parametrize("choice", ["none", "auto"])
def test_streamed_calls_follow_tool_choice(protocol, choice, monkeypatch):
    import json

    from ely.core.llm import LLM
    from ely.kernel.config import ModelCfg

    tool = {"name": "example", "parameters": {"type": "object", "properties": {}}}

    def events(url, body, **kwargs):
        if protocol == "anthropic":
            rows = [
                {"type": "message_start", "message": {"usage": {"input_tokens": 2}}},
                {
                    "type": "content_block_start",
                    "index": 0,
                    "content_block": {
                        "type": "tool_use",
                        "name": "example",
                        "id": "x",
                        "input": {},
                    },
                },
                {
                    "type": "message_delta",
                    "delta": {"stop_reason": "tool_use"},
                    "usage": {"output_tokens": 3},
                },
                {"type": "message_stop"},
            ]
        else:
            call = {
                "id": "x",
                "index": 0,
                "type": "function",
                "function": {"name": "example", "arguments": "{}"},
            }
            rows = [
                {
                    "choices": [
                        {"delta": {"tool_calls": [call]}, "finish_reason": "tool_calls"}
                    ],
                    "usage": {"total_tokens": 5},
                }
            ]
        for row in rows:
            yield "data: " + json.dumps(row)

    monkeypatch.setattr("ely.core.llm.post_stream", events)
    monkeypatch.setattr(
        "ely.core.llm.post_json", lambda *a, **kw: pytest.fail("no fallback")
    )
    result = LLM(ModelCfg(protocol=protocol)).chat(
        [{"role": "user", "content": "test"}],
        tools=[{"type": "function", "function": tool}],
        on_delta=Mock(),
        tool_choice=choice,
    )
    assert result.wants_tools is (choice == "auto")
    assert result.usage["total_tokens"] == 5
