"""Check server selection and request compatibility."""


import pytest

from ely import connect
from ely.core.llm import LLM
from ely.kernel.config import Config, ModelCfg


def test_discover_no_credentials(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setenv("ELY_API_KEY", "unused")
    monkeypatch.setattr(connect, "profile_home", lambda: tmp_path)

    def query(url, key):
        calls.append((url, key))
        return ["small"] if ":11434/" in url else []

    monkeypatch.setattr(connect, "models", query)
    connect.main(["--save"])
    assert len(calls) == 4 and all(not key for _, key in calls)
    assert "unused" not in (tmp_path / "connection.json").read_text()
    monkeypatch.delenv("ELY_MODEL_URL", raising=False)
    model = Config.load(tmp_path / "ely.toml").model
    assert model.name == "small" and model.base_url == "http://127.0.0.1:11434/v1"
    assert not LLM(model).headers


def test_choose_explicitly(tmp_path, monkeypatch):
    monkeypatch.setattr(connect, "profile_home", lambda: tmp_path)
    monkeypatch.setattr(connect, "models", lambda *_: ["one", "two"])
    with pytest.raises(SystemExit):
        connect.main(["--save"])
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("url", ["http://example.org", "https://test:pass@example.org", "https://example.org?key=value", "file:///test"])
def test_invalid_url(url):
    with pytest.raises(ValueError):
        connect.endpoint(url)


def test_cloud_profile(tmp_path, monkeypatch):
    monkeypatch.setattr(connect, "profile_home", lambda: tmp_path)
    monkeypatch.delenv("ELY_MODEL_URL", raising=False)
    monkeypatch.setenv("ELY_API_KEY", "placeholder")
    monkeypatch.setattr(connect, "models", lambda *_: pytest.fail("offline setup called server"))
    connect.main(["--url", "https://example.org/api/v1", "--model", "large", "--manual",
                  "--use-key", "--save", "--context", "8192"])
    assert "placeholder" not in (tmp_path / "connection.json").read_text()
    cfg = Config.load(tmp_path / "ely.toml").model
    assert cfg.name == "large" and cfg.ctx == 8192
    assert LLM(cfg).headers == {"Authorization": "Bearer placeholder"}
    monkeypatch.setenv("ELY_MODEL_URL", "http://127.0.0.1:1234/v1")
    monkeypatch.setenv("ELY_MODEL_NAME", "local")
    cfg = Config.load(tmp_path / "ely.toml").model
    assert cfg.name == "local" and cfg.base_url.endswith(":1234/v1")


def test_portable_chat(monkeypatch):
    llm = LLM(ModelCfg(name="test", protocol="compatible"))
    requests = []

    def post(url, body, **kwargs):
        requests.append((url, body))
        return {"choices": [{"message": {"content": "hello"}, "finish_reason": "stop"}]}

    monkeypatch.setattr("ely.core.llm.post_json", post)
    assert llm.count("你好") >= 2 and not requests
    assert llm.chat([{"role": "user", "content": "hi"}], preset="game").content == "hello"
    assert len(requests) == 1
    assert requests[0][0].endswith("/chat/completions")
    assert set(requests[0][1]) <= {"model", "messages", "max_tokens", "temperature", "top_p", "presence_penalty"}


def test_connection_roundtrip(tmp_path, monkeypatch):
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    events = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            events.append((self.path, self.headers.get("Authorization")))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"data":[{"id":"demo"}]}')

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            events.append((self.path, body))
            self.send_response(200)
            self.end_headers()
            if body.get("stream"):
                self.wfile.write(b'data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n\n')
            else:
                self.wfile.write(b'{"choices":[{"message":{"content":"ok"},"finish_reason":"stop"}]}')

    monkeypatch.setattr(connect, "profile_home", lambda: tmp_path)
    for key in ("ELY_MODEL_URL", "ELY_MODEL_NAME", "ELY_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        worker.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"
            connect.main(["--url", base, "--save"])
            llm = LLM(Config.load(tmp_path / "ely.toml").model)
            assert llm.health()[0]
            messages = [{"role": "user", "content": "test"}]
            assert llm.chat(messages, retries=1).content == "ok"
            assert "".join(llm.stream(messages)) == "ok"
        finally:
            server.shutdown()
            worker.join()
    assert events[:2] == [("/v1/models", None)] * 2
    assert len(events) == 4
    for path, body in events[2:]:
        assert path == "/v1/chat/completions"
        assert body["model"] == "demo"
        assert "chat_template_kwargs" not in body


def test_replace_is_explicit(tmp_path, monkeypatch):
    monkeypatch.setattr(connect, "profile_home", lambda: tmp_path)
    args = ["--url", "https://example.org", "--manual", "--save"]
    connect.main([*args, "--model", "first"])
    path = tmp_path / "connection.json"
    before = path.read_bytes()
    with pytest.raises(SystemExit):
        connect.main([*args, "--model", "second"])
    assert path.read_bytes() == before
    connect.main([*args, "--model", "second", "--replace"])
    assert path.read_bytes() != before
