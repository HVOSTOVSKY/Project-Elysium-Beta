"""Test model streaming and agent commands with local responses."""

import io
import logging
import sys
import threading
import time
from types import SimpleNamespace

import pytest

from ely.core import http, leaked_calls, llm
from ely.core.context import ContextManager
from ely.core.jsonworker import JsonWorker, WorkerError
from ely.kernel.config import _load_env
from ely.kernel.contracts import validate_tool_args


@pytest.mark.parametrize("stream", [False, True])
def test_http_watcher_finishes_on_success_and_early_close(monkeypatch, stream):
    response = io.BytesIO(b"{}\n")
    response.status = 200
    conn = SimpleNamespace(sock=None, close=lambda: None)
    monkeypatch.setattr(
        http, "_request", lambda *a, **kw: http._Response(response, conn)
    )
    created = []
    start = threading.Thread.start

    def watch(thread):
        created.append(thread)
        start(thread)

    monkeypatch.setattr(threading.Thread, "start", watch)
    abort = threading.Event()
    try:
        if stream:
            lines = http.post_stream("test", {}, abort=abort)
            assert next(lines) == "{}"
            lines.close()
        else:
            assert http.post_json("test", {}, abort=abort) == {}
        for t in created:
            t.join(0.5)
            assert not t.is_alive()
        assert response.closed and not abort.is_set()
    finally:
        abort.set()


@pytest.mark.parametrize("answer", ['{"id":55}', "[]", "null", '{"id":true}'])
def test_worker_rejects_unrelated_answer_and_stops_timer(answer):
    code = f"""print('{{"ready":true}}')
input()
print({answer!r})
for line in __import__('sys').stdin:
    print(line)
"""
    worker = JsonWorker(
        lambda: [sys.executable, "-uc", code],
        "test",
        load_sec=3,
        idle_sec=60,
        log=logging.getLogger("test"),
    )
    try:
        with pytest.raises(WorkerError):
            worker.ask({}, 2)
    finally:
        worker.stop()
    assert not worker.alive()
    assert worker._reaper is None


def test_request_id_cannot_be_overridden():
    code = """import sys
print('{"ready":true}')
for line in sys.stdin:
    print(line)
"""
    worker = JsonWorker(
        lambda: [sys.executable, "-uc", code],
        "test",
        load_sec=3,
        idle_sec=60,
        log=logging.getLogger("test"),
    )
    try:
        assert worker.ask({"id": 500, "text": "a"}, 2) == {"id": 1, "text": "a"}
        assert worker.ask({"text": "b"}, 2) == {"id": 2, "text": "b"}
    finally:
        worker.stop()
    assert worker._reaper is None


def test_sse_no_space_and_chunked_tool_without_index(monkeypatch):
    client = llm.LLM(
        SimpleNamespace(
            default_preset="exact",
            base_url="test",
            api_key="",
            read_timeout=5,
            connect_timeout=5,
        )
    )

    def stream(*args, **kwargs):
        yield 'data:{"choices":[{"delta":{"content":"ок"}}]}'
        yield 'data: {"choices":[{"delta":{"tool_calls":[{"function":{"name":"get","arguments":"{"}}]}}]}'
        yield 'data: {"choices":[{"delta":{"tool_calls":[{"function":{"arguments":"}"}}]}}]}'
        yield "data:[DONE]"

    monkeypatch.setattr(llm, "post_stream", stream)
    monkeypatch.setattr(llm.LLM, "_stream_tools", None)
    chunks = []
    answer = client._chat_streamed({}, chunks.append, None, time.monotonic() + 5)
    assert chunks == ["ок"]
    assert answer and answer.content == "ок"
    assert len(answer.tool_calls) == 1
    assert answer.tool_calls[0].name == "get"
    assert answer.tool_calls[0].args == {}


def test_malformed_list_cannot_stall_parser(monkeypatch):
    parse = leaked_calls._value
    seen = set()

    def bounded(value, index, *args):
        if index in seen:
            pytest.fail("повторный разбор того же символа")
        seen.add(index)
        return parse(value, index, *args)

    monkeypatch.setattr(leaked_calls, "_value", bounded)
    raw = "<|call:demo{x:[1,2}"
    assert leaked_calls.salvage(raw, {"demo"}) == (raw, [])


def test_deep_call_stays_text():
    raw = "<|call:demo{x:" + "[" * 1500 + "0" + "]" * 1500 + "}"
    assert leaked_calls.salvage(raw, {"demo"}) == (raw, [])


@pytest.mark.parametrize(
    ("schema", "value"),
    [
        ({"type": "number"}, float("nan")),
        ({"type": "integer", "maximum": 3}, 42),
        ({"type": "number", "minimum": 0}, -0.1),
        ({"type": "string", "enum": ["one", "two"]}, "three"),
        (
            {
                "type": "object",
                "required": ["id"],
                "properties": {"id": {"type": "integer"}},
            },
            {},
        ),
        ({"type": "object", "properties": {"id": {"type": "integer"}}}, {"id": True}),
    ],
)
def test_schema_constraints(schema, value):
    with pytest.raises(TypeError):
        validate_tool_args({"properties": {"x": schema}}, {"x": value})


def test_union_accepts_null_and_integer():
    schema = {"properties": {"x": {"type": ["integer", "null"]}}}
    for x in (None, 5):
        assert validate_tool_args(schema, {"x": x}) == {"x": x}


def test_empty_retained_tail():
    context = ContextManager(
        SimpleNamespace(count=len),
        SimpleNamespace(
            model=SimpleNamespace(ctx=500),
            agent=SimpleNamespace(keep_first=1, keep_last=0, compact_at=0.8),
        ),
    )
    assert context._heal_boundary([{"role": "system"}, {"role": "assistant"}], 2) == 2


def test_env_bad_keys_do_not_block_following_lines(tmp_path, monkeypatch):
    name = "ELY_TEST_LATER_VALUE"
    monkeypatch.delenv(name, raising=False)
    path = tmp_path / ".env"
    path.write_text(f"=empty\nbad\x00key=bad\n{name}=ok\n")
    try:
        _load_env(path)
        import os

        assert os.environ.get(name) == "ok"
    finally:
        monkeypatch.delenv(name, raising=False)
