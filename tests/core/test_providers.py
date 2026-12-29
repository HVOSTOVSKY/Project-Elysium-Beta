import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from ely.app import App
from ely.kernel import Config
from ely.kernel.config import ModelCfg
from ely.providers import ENGINES, role_model


@pytest.mark.parametrize(
    "provider",
    [
        "llama.cpp",
        "ollama",
        "lmstudio",
        "vllm",
        "tabbyapi",
        "openai",
        "anthropic",
        "openrouter",
        "compatible",
    ],
)
def test_presets(provider):
    cfg = role_model(
        ModelCfg(api_key="do-not-inherit"),
        {
            "provider": provider,
            "model": "small",
            "url": "http://localhost:9000/v1",
            "key_env": "ELY_TEST_KEY",
        },
        {"ELY_TEST_KEY": "test-key"},
    )
    assert cfg.api_key == "test-key" and cfg.name == "small" and provider in ENGINES
    if provider == "ollama":
        local = role_model(
            ModelCfg(api_key="ignored"), {"provider": provider, "model": "local"}, {}
        )
        assert not local.api_key and local.base_url.endswith("11434/v1")


@pytest.mark.parametrize(
    "data",
    [
        {"model": "model", "provider": "bogus"},
        {"model": "model", "provider": "openrouter"},
        {"model": "model", "provider": "ollama", "url": "http://example.org"},
        {"model": "model", "provider": "lmstudio", "api_key": "embedded"},
        {"model": "model", "provider": "ollama", "key_env": "PATH"},
    ],
)
def test_invalid(data):
    with pytest.raises(ValueError):
        role_model(ModelCfg(), data, {})


def test_role_transport(tmp_path, monkeypatch):
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((self.path, self.headers, req))
            if self.path.endswith("messages"):
                reply = {
                    "content": [
                        {"type": "text", "text": "hello"},
                        {
                            "type": "tool_use",
                            "id": "a",
                            "name": "read",
                            "input": {"word": "本"},
                        },
                    ],
                    "stop_reason": "tool_use",
                    "usage": {"input_tokens": 5, "output_tokens": 10},
                }
            else:
                reply = {
                    "choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}]
                }
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(reply).encode())

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    url = f"http://127.0.0.1:{srv.server_port}/v1"
    monkeypatch.setenv("ELY_PRIVATE_KEY", "only-anthropic")
    path = tmp_path / "ely.toml"
    path.write_text(
        "".join(
            f'[roles.{role}]\nprovider="{p}"\nmodel="{role}-test"\nurl="{url}"\n'
            for role, p in [
                ("chat", "ollama"),
                ("code", "lmstudio"),
                ("fast", "vllm"),
                ("vision", "anthropic"),
            ]
        )
        + 'key_env="ELY_PRIVATE_KEY"\n'
    )
    app = App(Config.load(path))
    try:
        msg = [{"role": "user", "content": "test"}]
        for role in ("chat", "code", "fast"):
            assert app.model_for(role).chat(msg).content == "OK"
            path, headers, body = calls[-1]
            assert (
                path == "/v1/chat/completions"
                and not headers.get("Authorization")
                and body["model"] == role + "-test"
            )
        messages = [
            {"role": "system", "content": "system"},
            *msg,
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {"id": "a", "function": {"name": "read", "arguments": "{}"}}
                ],
            },
            {"role": "tool", "tool_call_id": "a", "content": "ok"},
            {
                "role": "user",
                "content": [
                    {
                        "type": "image_url",
                        "image_url": {"url": "data:image/png;base64,YWJj"},
                    }
                ],
            },
        ]
        reply = app.model_for("vision").chat(
            messages,
            tools=[
                {
                    "type": "function",
                    "function": {"name": "read", "parameters": {"type": "object"}},
                }
            ],
        )
        path, headers, body = calls[-1]
        assert headers.get("x-api-key") == "only-anthropic" and not headers.get(
            "Authorization"
        )
        assert (
            path == "/v1/messages"
            and body["system"] == "system"
            and body["tools"][0]["input_schema"] == {"type": "object"}
        )
        assert [x["type"] for x in body["messages"][-1]["content"]] == [
            "tool_result",
            "image",
        ]
        assert (
            reply.tool_calls[0].args == {"word": "本"}
            and reply.usage["total_tokens"] == 15
        )
        assert "only-anthropic" not in repr(app.cfg)
        with pytest.raises(ValueError):
            app.model_for("unknown")
    finally:
        app.close()
        srv.shutdown()
        srv.server_close()
        t.join()


def test_anthropic_streamed_calls(monkeypatch):
    from ely.core.llm import LLM

    rows = [
        {"type": "message_start", "message": {"usage": {"input_tokens": 3}}},
        {
            "type": "content_block_start",
            "index": 0,
            "content_block": {"type": "text", "text": ""},
        },
        {"type": "content_block_delta", "index": 0, "delta": {"text": "yes"}},
        {
            "type": "content_block_start",
            "index": 1,
            "content_block": {
                "type": "tool_use",
                "name": "read",
                "id": "t",
                "input": {},
            },
        },
        {"type": "content_block_delta", "index": 1, "delta": {"partial_json": '{"a":'}},
        {"type": "content_block_delta", "index": 1, "delta": {"partial_json": "3}"}},
        {
            "type": "message_delta",
            "delta": {"stop_reason": "tool_use"},
            "usage": {"output_tokens": 2},
        },
        {"type": "message_stop"},
    ]

    def events(url, body, **kw):
        assert url.endswith("/messages") and body["stream"]
        return ["data: " + json.dumps(r) for r in rows]

    monkeypatch.setattr("ely.core.llm.post_stream", events)
    seen = []
    reply = LLM(ModelCfg(protocol="anthropic")).chat(
        [{"role": "user", "content": "ok"}], on_delta=seen.append
    )
    assert (
        seen == ["yes"]
        and reply.usage["total_tokens"] == 5
        and reply.tool_calls[0].args == {"a": 3}
    )
