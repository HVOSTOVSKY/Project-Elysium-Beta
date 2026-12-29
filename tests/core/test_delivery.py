"""Exercise polling and replay over loopback without platform accounts."""

import json
import threading
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest

from ely.channels import Transport, request
from ely.core.store import Store
from ely.i18n import pack


@pytest.fixture
def gateway():
    sent = []
    received = []

    class Server(BaseHTTPRequestHandler):
        def respond(self):
            size = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(size)) if size else {}
            route = urlsplit(self.path).path
            received.append((route, body, self.headers.get("Authorization")))
            status = 200
            if route.endswith("/getUpdates"):
                reply = {"ok": True, "result": []}
            elif route.endswith("/sync"):
                reply = {"next_batch": "end", "rooms": {"join": {}}}
            elif self.command == "GET":
                reply = []
            else:
                sent.append((route, body))
                if len(sent) == 2:
                    status = 429 if route.endswith("/sendMessage") else 503
                reply = {"ok": status == 200, "id": "42", "channel_id": "7", "event_id": "$test",
                         "result": {"message_id": len(sent)}}
            self.send_response(status)
            self.end_headers()
            self.wfile.write(json.dumps(reply).encode())

        do_GET = do_POST = do_PUT = respond

    with ThreadingHTTPServer(("127.0.0.1", 0), Server) as server:
        thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        )
        thread.start()
        try:

            def call(method, url, headers, data):
                parts = urlsplit(url)
                return request(
                    method,
                    f"http://127.0.0.1:{server.server_port}"
                    + parts.path
                    + ("?" + parts.query if parts.query else ""),
                    headers,
                    data,
                )

            yield call, received, sent
        finally:
            server.shutdown()
            thread.join()


@pytest.mark.parametrize("name", ["telegram", "matrix", "discord"])
@pytest.mark.parametrize("revoked", [False, True])
def test_restart_after_partial_send_without_redelivery(
    tmp_path, gateway, name, revoked
):
    call, received, sent = gateway
    options = {
        "users": ["7", "8"],
        "rooms": ["7", "8"],
        "server": "https://example.org",
    }
    text = "猫" * 3910
    generated = []

    def reply(scope, message):
        generated.append((scope, message))
        return text

    def make():
        store = Store(tmp_path / "profile.db")
        chat = SimpleNamespace(
            app=SimpleNamespace(store=store), ui=pack("en")["ui"], reply=reply
        )
        return Transport(chat, name, options, "fixture", call)

    client = make()
    with closing(client.db):
        with pytest.raises(OSError):
            client.deliver("377", "7", "7", "roll")
        client.deliver("377", "8", "8", "different sender")
        assert len(sent) == 2
    if revoked:
        options["users"] = ["8"]
    restarted = make()
    with closing(restarted.db):
        restarted.poll()
        restarted.poll()
        restarted.deliver("377", "7", "7", "roll")
        assert len(generated) == 1
        if revoked:
            assert len(sent) == 2
        else:
            assert sent[1] == sent[2]
            field = {"matrix": "body", "discord": "content", "telegram": "text"}[name]
            assert "".join(s[1][field] for s in [sent[0], *sent[2:]]) == text
        assert (
            restarted.db.execute("SELECT body,part FROM channel_delivery").fetchone()[0]
            is None
        )
        assert all(
            x[2]
            == {"telegram": None, "matrix": "Bearer fixture", "discord": "Bot fixture"}[
                name
            ]
            for x in received
        )


def test_telegram_lost_reply_over_loopback(tmp_path):
    """The gateway reads a POST completely, then closes without a response."""
    from http.client import RemoteDisconnected

    received = []

    class Disconnect(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            received.append(body["text"])
            self.close_connection = True

    with ThreadingHTTPServer(("127.0.0.1", 0), Disconnect) as server:
        thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        )
        thread.start()

        def call(method, url, headers, data):
            return request(
                method,
                f"http://127.0.0.1:{server.server_port}/sendMessage",
                headers,
                data,
            )

        try:
            for attempt in range(2):
                store = Store(tmp_path / "profile.db")
                with closing(store.db):
                    chat = SimpleNamespace(
                        app=SimpleNamespace(store=store),
                        ui=pack("en")["ui"],
                        reply=lambda *_, attempt=attempt: (
                            "answer" if not attempt else pytest.fail("regenerated")
                        ),
                    )
                    t = Transport(chat, "telegram", {"users": ["7"]}, "fixture", call)
                    if not attempt:
                        with pytest.raises(RemoteDisconnected):
                            t.deliver("1", "7", "7", "start")
                    else:
                        t._retry_pending()
                        t.deliver("1", "7", "7", "start")
        finally:
            server.shutdown()
            thread.join()
    assert received == ["answer"]
