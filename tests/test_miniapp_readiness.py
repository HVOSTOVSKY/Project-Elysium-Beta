"""Check the temporary tunnel without publishing to a real chat."""

import socket
from threading import Event, current_thread
from types import SimpleNamespace

import pytest

from modules.communications.miniapp import server, tunnel

FIRST = "https://first.trycloudflare.com"
NEXT = "https://next.trycloudflare.com"


def test_registry_teardown_closes_owned_listener_and_rejects_late_tunnel(monkeypatch):
    from unittest.mock import Mock

    from modules.communications.miniapp.plugin import MiniApp

    service = MiniApp()
    service.setup(SimpleNamespace())
    bot = Mock()
    channels = {
        "telegram": SimpleNamespace(bot=bot, _audience=lambda: ["72"]),
        "local_web": SimpleNamespace(enabled=True, access_key="test", port=8770),
    }
    cfg = SimpleNamespace(
        legacy_profile=True,
        raw_sections={"miniapp": {"port": 0, "quick_tunnel": True}},
        telegram=SimpleNamespace(enabled=True, token="test", webapp_url=""),
    )
    service.app = SimpleNamespace(cfg=cfg, registry=SimpleNamespace(channels=channels))
    route = Mock()
    monkeypatch.setattr(tunnel, "Tunnel", lambda listener, callback: route)
    service.start()
    listener = service._server
    try:
        assert listener.fileno() >= 0
        service.on_url(FIRST).join(2)
        assert bot.call.call_count == 1
        service.teardown()
        service.teardown()
        assert service.ctx is None
        assert listener.fileno() == -1
        route.stop.assert_called_once_with()
        assert bot.call.call_count == 2
        assert bot.call.call_args.kwargs["menu_button"] == {"type": "commands"}
        assert service.on_url(NEXT) is None
        assert not service.url and bot.call.call_count == 2
    finally:
        service.stop()


def test_delayed_menu_cannot_publish_after_teardown():
    from unittest.mock import Mock

    from modules.communications.miniapp.plugin import MiniApp

    service = MiniApp()
    service.setup(SimpleNamespace())
    bot = Mock()
    entered, resume = Event(), Event()

    def audience():
        entered.set()
        resume.wait(4)
        return ["72"]

    channel = SimpleNamespace(bot=bot, _audience=audience)
    service.app = SimpleNamespace(registry=SimpleNamespace(channels={"telegram": channel}))
    worker = service.on_url(FIRST)
    try:
        assert entered.wait(2)
        service.teardown()
    finally:
        resume.set()
        worker.join(2)
    assert not worker.is_alive() and not service.url
    bot.call.assert_not_called()


def route(monkeypatch, output, announce):
    done = Event()

    class Output:
        def __iter__(self):
            yield from output()

        def close(self):
            done.set()

    proc = SimpleNamespace(
        stdout=Output(),
        poll=lambda: 0 if done.is_set() else None,
        wait=lambda timeout: 0,
        terminate=done.set,
    )
    monkeypatch.setattr(tunnel.shutil, "which", lambda name: "/fake/cloudflared")
    monkeypatch.setattr(tunnel.subprocess, "Popen", lambda *a, **kw: proc)
    listener = SimpleNamespace(server_address=("127.0.0.1", 8771))
    return tunnel.Tunnel(listener, announce)


def test_delay_announcement_until_external_page_matches(monkeypatch):
    published, checked, release = Event(), Event(), Event()
    calls, probes = [], []

    def announce(base):
        calls.append(base)
        published.set()

    def probe(base):
        probes.append(base)
        if len(probes) == 1:
            checked.set()
            return False
        return release.wait(2)

    def output():
        yield FIRST
        yield FIRST
        try:
            assert not calls
            assert checked.wait(2)
            assert not calls
        finally:
            release.set()
        assert published.wait(2)

    monkeypatch.setattr(tunnel, "ready", probe, raising=False)
    worker = route(monkeypatch, output, announce)
    worker.retry = 0.01
    worker._once()
    assert calls == [FIRST]
    assert probes == [FIRST, FIRST]


@pytest.mark.parametrize("rotate", [False, True])
def test_late_result_after_shutdown_or_rotation_is_discarded(monkeypatch, rotate):
    started, release, returned, published = Event(), Event(), Event(), Event()
    calls, threads = [], []

    def probe(base):
        threads.append(current_thread())
        if base == FIRST:
            started.set()
            release.wait(3)
            returned.set()
        return True

    def announce(base):
        if base:
            calls.append(base)
            published.set()

    def output():
        yield FIRST
        assert not calls
        assert started.wait(2)
        if rotate:
            yield NEXT
            assert published.wait(2)

    monkeypatch.setattr(tunnel, "ready", probe, raising=False)
    worker = route(monkeypatch, output, announce)
    try:
        worker._once()
    finally:
        release.set()
    assert returned.wait(2)
    for thread in threads:
        thread.join(2)
        assert not thread.is_alive()
    assert calls == ([NEXT] if rotate else [])


def test_only_the_exact_public_page_is_ready(monkeypatch):
    from http.client import HTTPConnection
    from threading import Thread

    seen = []
    with server.make(("127.0.0.1", 0), lambda: "") as srv:
        thread = Thread(target=srv.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            pages = []
            for path in ("/telegram", "/telegram/static/index.html"):
                conn = HTTPConnection(*srv.server_address, timeout=5)
                try:
                    conn.request("GET", path)
                    response = conn.getresponse()
                    assert response.status == 200
                    pages.append(response.read())
                finally:
                    conn.close()
        finally:
            srv.shutdown()
            thread.join(2)
    page = pages[0]
    assert page == pages[1]
    assert b"__BOOT__" not in page and b"__V__" not in page
    assert f"app.js?v={server.version()}".encode() in page

    class Connection:
        def __init__(self, host, *, timeout):
            assert host == "first.trycloudflare.com"
            assert 0 < timeout <= 10

        def request(self, method, path):
            assert (method, path) == ("GET", "/telegram")

        def getresponse(self):
            if self.code is None:
                raise socket.gaierror("not ready")
            return SimpleNamespace(
                status=self.code, read=lambda limit: self.body[:limit]
            )

        def close(self):
            seen.append(self.code)

    monkeypatch.setattr(tunnel, "HTTPSConnection", Connection, raising=False)
    for code, body, ok in [
        (None, b"", False),
        (503, page, False),
        (302, page, False),
        (200, b"waiting", False),
        (200, page + b"!", False),
        (200, page, True),
    ]:
        Connection.code, Connection.body = code, body
        assert tunnel.ready(FIRST) is ok
    for invalid in (
        "http://first.trycloudflare.com",
        FIRST + ".example.org",
        FIRST + "/elsewhere",
        FIRST + ":444",
        FIRST + "@other.test",
    ):
        assert not tunnel.ready(invalid)
    assert seen == [None, 503, 302, 200, 200, 200]


def test_opening_retry_text_is_safe_before_locales_load(monkeypatch):
    import json
    from html.parser import HTMLParser

    class Page(HTMLParser):
        labels = None

        def handle_starttag(self, tag, attrs):
            values = dict(attrs)
            if "data-startup" in values:
                self.labels = json.loads(values["data-startup"])

    original = server.pack
    label = """Try "again" & </script><test>"""
    monkeypatch.setattr(server, "pack", lambda lang: {
        **original(lang), "mini": {**original(lang)["mini"], "reconnect": label}
    })
    html = server.opening_page().decode()
    page = Page()
    page.feed(html)
    assert page.labels is not None and set(page.labels) == set(server.LANGUAGES)
    assert all(pair[1] == label for pair in page.labels.values())
    assert "<test>" not in html
