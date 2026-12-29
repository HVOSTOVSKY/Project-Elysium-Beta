"""Verify model availability against the server catalog."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from ely.core.llm import LLM
from ely.kernel.config import ModelCfg


def test_health_needs_configured_model():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            assert self.path == "/v1/models"
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(self.server.payload).encode())

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(
            target=server.serve_forever, args=(0.02,), daemon=True
        )
        worker.start()
        try:
            llm = LLM(
                ModelCfg(
                    base_url=f"http://127.0.0.1:{server.server_port}/v1", name="test"
                )
            )
            server.payload = {"data": [{"id": "test"}]}
            assert llm.health()[0]
            for payload in ({"data": []}, {}, {"data": [{"id": "other"}]}):
                server.payload = payload
                assert not llm.health()[0], payload
        finally:
            server.shutdown()
            worker.join()


def test_request_body_stays_at_configured_origin(monkeypatch):
    from unittest.mock import MagicMock

    import pytest

    from ely.core import http

    for status in (307, 308):
        connection = MagicMock()
        redirect = MagicMock(status=status)
        redirect.getheader.return_value = "https://other.invalid/v1/chat/completions"
        connection.getresponse.side_effect = [redirect, MagicMock(status=200)]
        monkeypatch.setattr(http, "_connection", lambda *_args, conn=connection: conn)
        with pytest.raises(http.HTTPError):
            http._request(
                "POST",
                "https://example.invalid/v1/chat/completions",
                data={"messages": []},
            )
        assert connection.request.call_count == 1


def test_no_provider_credentials_on_foreign_origin(monkeypatch):
    from unittest.mock import MagicMock

    from ely.core import http

    conn = MagicMock()
    redirect = MagicMock(status=302)
    redirect.getheader.return_value = "https://other.invalid/v1/models"
    conn.getresponse.side_effect = [redirect, MagicMock(status=200)]
    monkeypatch.setattr(http, "_connection", lambda *_: conn)
    with http._request(
        "GET",
        "https://api.example.invalid/v1/models",
        headers={"X-Api-Key": "fixture", "Authorization": "test"},
    ):
        assert (
            not {"X-Api-Key", "Authorization"}
            & conn.request.call_args.kwargs["headers"].keys()
        )
