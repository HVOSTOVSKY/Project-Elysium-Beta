"""A local chat tab must never hold the desktop credential."""

import json
import logging
import re
import socket
import sys
from http.client import HTTPConnection
from types import SimpleNamespace

import pytest

from modules.communications.local_web.plugin import LocalWebPlugin

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="Linux owner check"
)
NAV = {
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Dest": "document",
}
FETCH = {
    "Sec-Fetch-Site": "same-origin",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Dest": "empty",
}


@pytest.fixture()
def web(tmp_path, monkeypatch):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    cfg = SimpleNamespace(
        webui={"enabled": True, "port": port},
        paths=SimpleNamespace(home=tmp_path),
        locale="en",
    )
    panel = LocalWebPlugin()
    panel.setup(SimpleNamespace(cfg=cfg, log=logging.getLogger("local-chat")))
    panel.app = SimpleNamespace()
    monkeypatch.setattr(panel, "chat_runtime", lambda: {"profile": "local"})
    monkeypatch.setattr(panel, "status", lambda: {"private": True})
    monkeypatch.setattr(
        panel, "conversation_state", lambda: {"mark": 5, "revision": "r1"}
    )
    monkeypatch.setattr(panel, "chat_history", lambda: {"messages": []})
    monkeypatch.setattr(panel, "check_conversation", lambda rev: None)
    monkeypatch.setattr(panel, "chat_send", lambda text, files=None: {"job": text})
    panel.start()
    try:
        yield panel
    finally:
        panel.stop()


def call(web, path="/", headers=None, body=None):
    conn = HTTPConnection("127.0.0.1", web.port, timeout=5)
    try:
        conn.request(
            "GET" if body is None else "POST",
            path,
            None if body is None else json.dumps(body),
            headers or {},
        )
        res = conn.getresponse()
        return res.status, res.headers, res.read().decode("utf8", "replace")
    finally:
        conn.close()


def tab(web):
    status, headers, html = call(web, headers=NAV)
    assert status == 200 and web.access_key not in html
    assert headers["Content-Type"].startswith("text/html")
    assert headers["Cache-Control"] == "no-store"
    assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
    assert not headers["Set-Cookie"]
    key = re.search(r'const localChatKey="([a-zA-Z0-9_-]{32,})";', html)[1]
    return {**FETCH, "X-Elysium-Chat": key}


def test_local_browser_has_only_conversation_access(web):
    headers = tab(web)
    assert json.loads(call(web, "/api/status", headers)[2]) == {
        "runtime": {"profile": "local"}
    }
    assert json.loads(call(web, "/api/chat/mark", headers)[2])["mark"] == 5
    assert json.loads(call(web, "/api/chat_history", headers)[2])["messages"] == []
    post = {
        **headers,
        "Origin": f"http://127.0.0.1:{web.port}",
        "Content-Type": "application/json",
    }
    assert json.loads(
        call(web, "/api/chat/send", post, {"text": "hello", "revision": "r1"})[2]
    ) == {"job": "hello"}
    for path in (
        "/api/plugins",
        "/api/settings",
        "/api/chat/snapshot",
        "/api/health",
        "/telegram/api/home",
        "/api/tasks",
        "/api/doctor",
        "/avatar",
        "/api/chat_history/../plugins",
    ):
        assert call(web, path, headers)[0] == 403
    for path in (
        "/api/control",
        "/api/chat",
        "/api/settings",
        "/api/game/act",
        "/telegram/api/chat",
    ):
        assert call(web, path, post, {})[0] == 403
    assert (
        call(web, "/api/status", {"X-Elysium-Key": web.access_key})[2]
        == '{"private": true}'
    )


@pytest.mark.parametrize(
    "override",
    [
        {"Sec-Fetch-Site": "cross-site"},
        {"Sec-Fetch-Site": "same-site"},
        {"Sec-Fetch-Dest": "iframe"},
        {"Sec-Fetch-Mode": "cors"},
        {"Host": "invalid.test"},
        {"Origin": "https://invalid.test"},
        {"X-Forwarded-For": "127.0.0.1"},
        {"Forwarded": "for=127.0.0.1"},
        {"X-Elysium-Key": "invalid"},
    ],
)
def test_root_rejects_untrusted_navigation(web, override):
    assert call(web, headers={**NAV, **override})[0] == 403


def test_no_ambient_auth_or_desktop_port(web, monkeypatch):
    assert call(web)[0] == 403
    assert call(web, "/api/chat_history", NAV)[0] == 403
    assert call(web, "/api/chat_history", FETCH)[0] == 403
    web.stop()
    web.port = 0
    web.start()
    assert call(web, headers=NAV)[0] == 403


def test_chat_page_rejects_wrong_session_origin_and_non_json(web):
    headers = tab(web)
    for change in (
        {"Sec-Fetch-Site": "cross-site"},
        {"Sec-Fetch-Site": "same-site"},
        {"Origin": "null"},
        {"Host": "evil.test"},
        {"X-Elysium-Chat": "wrong"},
        {"X-Elysium-Key": "wrong"},
        {"Sec-Fetch-Dest": "document"},
    ):
        assert call(web, "/api/chat/mark", {**headers, **change})[0] == 403
    for change in (
        {"Origin": "http://localhost:88"},
        {"Origin": ""},
        {"Content-Type": "text/plain"},
        {"Origin": f"http://localhost:{web.port}"},
    ):
        post = {
            **headers,
            "Origin": f"http://127.0.0.1:{web.port}",
            "Content-Type": "application/json",
            **change,
        }
        assert call(web, "/api/chat/reset", post, {})[0] == 403
    web.stop()
    web.start()
    assert call(web, "/api/chat/mark", headers)[0] == 403


def test_unknown_socket_owner_cannot_get_a_browser_grant(web, monkeypatch):
    from modules.communications.local_web import browser_access

    monkeypatch.setattr(browser_access, "owner_connection", lambda *a: False)
    assert call(web, headers=NAV)[0] == 403
    assert call(web, headers={"X-Elysium-Key": web.access_key})[0] == 200


def test_private_dynamic_port_cannot_turn_into_a_chat_listener(web):
    web.stop()
    web.setup(
        SimpleNamespace(
            cfg=SimpleNamespace(
                paths=web.ctx.cfg.paths, webui={"enabled": True, "port": 0}, locale="en"
            ),
            log=web.log,
        )
    )
    web.start()
    assert call(web, headers=NAV)[0] == 403
    web.stop()
    web.start()
    assert call(web, headers=NAV)[0] == 403


def test_chat_stop_cannot_control_other_tasks_and_images_are_scoped(web, monkeypatch):
    headers = tab(web)
    post = {
        **headers,
        "Origin": f"http://127.0.0.1:{web.port}",
        "Content-Type": "application/json",
    }
    stopped = []
    monkeypatch.setattr(web, "owner_scope", lambda: "web:owner")
    web._agent = SimpleNamespace(
        scope="other", busy=True, force_stop=lambda: stopped.append(True)
    )
    assert call(web, "/api/chat/stop", post, {"action": "stop"})[0] == 200
    assert not stopped
    web._agent.scope = "web:owner"
    assert call(web, "/api/chat/stop", post, {"action": "model_stop"})[0] == 400
    assert not stopped
    assert call(web, "/api/chat/stop", post, {"action": "stop"})[0] == 200
    assert stopped == [True]
    web._agent = None
    images = {**FETCH, "Sec-Fetch-Dest": "image", "Sec-Fetch-Mode": "no-cors"}
    monkeypatch.setattr(web, "image_bytes", lambda name: (b"cached", "image/png"))
    web._jobs["t"] = {"_chat_scope": "other", "images": ["one.png"]}
    assert call(web, "/img/one.png", images)[0] == 404
    web._jobs["t"]["_chat_scope"] = "web:owner"
    assert call(web, "/img/one.png", images)[0] == 200
    assert (
        call(web, "/img/one.png", {**images, "Sec-Fetch-Site": "cross-site"})[0] == 403
    )
