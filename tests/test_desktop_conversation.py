"""Exercise the native chat API through the actual loopback server."""

from urllib.error import HTTPError

import pytest
from test_telegram_shared_history import ask, history
from test_telegram_shared_history import linked as linked
from test_workstation_port import query, wait_for_web_reply

from ely.workstation import backend


@pytest.fixture
def desktop(linked):
    _, panel, _ = linked
    with backend(panel.app) as env:
        url = "http://127.0.0.1:" + env["ELY_WORKSTATION_PORT"]
        headers = {"Origin": url, "X-Elysium-Key": env["ELY_WORKSTATION_KEY"]}
        yield lambda path, body=None: query(url, "/api/" + path, headers, body)


def test_snapshot_keeps_cursor_and_messages_together(desktop, linked):
    t, panel, _ = linked
    panel.chat("private opening")
    first = desktop("chat/snapshot")
    assert first["unified"] is False
    assert first["messages"] == panel.chat_history()["messages"]
    cursor = f'?revision={first["revision"]}&mark={first["mark"]}'
    assert "messages" not in desktop("chat/snapshot" + cursor)
    desktop("chat/unified", {"on": True, "revision": first["revision"]})
    shared = desktop("chat/snapshot" + cursor)
    assert shared["unified"] and shared["lane"] != first["lane"]
    assert shared["messages"] == []
    ask(t, 1, "from phone")
    update = desktop(f'chat/snapshot?revision={shared["revision"]}&mark={shared["mark"]}')
    assert update["revision"] == shared["revision"]
    assert update["mark"] > shared["mark"]
    assert [x["text"] for x in update["messages"]] == ["from phone", "Filed"]
    panel.set_unified(False)
    assert desktop("chat/snapshot")["messages"] == first["messages"]


def test_stale_desktop_rejected_before_side_effects(desktop, linked, monkeypatch):
    _, panel, model = linked
    stale = desktop("chat/mark")["revision"]
    panel.set_unified(True)
    called = []
    monkeypatch.setattr(panel, "_sticker_file", lambda key: called.append(key))
    for path, body in (
        ("chat/send", {"text": "do not forward"}),
        ("chat/send", {"text": "", "files": [{"name": "draft.txt", "data": "YQ=="}]}),
        ("chat/reset", {}),
        ("chat/unified", {"on": False}),
        ("stickers/send", {"id": "private"}),
    ):
        with pytest.raises(HTTPError) as err:
            desktop(path, {**body, "revision": stale})
        assert err.value.code == 400
        assert b"conversation" in err.value.read()
    assert not called and not model.called
    assert panel.unified_on() and not history(panel)
    assert not (panel.ctx.cfg.paths.scratch / "inbox").exists()


def test_reset_invalidates_outstanding_desktop_requests(desktop, linked):
    _, panel, _ = linked
    current = desktop("chat/mark")
    sent = desktop("chat/send", {"text": "old text", "revision": current["revision"]})
    done = wait_for_web_reply(panel, sent["job"])
    assert done["history_mark"] == panel.unified_mark()
    desktop("chat/reset", {"revision": current["revision"]})
    with pytest.raises(HTTPError):
        desktop("chat/send", {"text": "stale", "revision": current["revision"]})
    assert desktop("chat/snapshot")["messages"] == []


def test_even_an_empty_reset_expires_stale_desktop_and_queued_phone_turns(desktop, linked):
    t, panel, model = linked
    panel.set_unified(True)
    first = desktop("chat/snapshot")
    assert first["messages"] == []
    t.inbox.accept(1, "72", "72", "before reset", 1, direct=True)
    desktop("chat/reset", {"revision": first["revision"]})
    t.inbox.drain()
    assert not model.called
    second = desktop("chat/snapshot")
    assert second["revision"] != first["revision"]
    assert second["messages"] == []
    with pytest.raises(HTTPError):
        desktop("chat/send", {"text": "private draft", "revision": first["revision"]})
    ask(t, 2, "after reset")
    assert history(panel) == ["after reset", "Filed"]
