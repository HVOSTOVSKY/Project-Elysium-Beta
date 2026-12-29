"""The installed web client uses the local panel and its own authenticated entry point."""

import threading
from contextlib import closing, contextmanager
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import urlopen

import pytest
from test_telegram_shared_history import linked as linked
from test_web_attachments import ONE, item
from test_workstation_port import prepare, query, wait_for_web_reply

import install
from ely.app import App
from ely.conversation import Conversations
from ely.core.llm import LLM, Reply
from ely.kernel.config import Config
from ely.web import server


@contextmanager
def live(cfg, mini=False):
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat, server(chat, 0, mini=mini) as http:
        worker = threading.Thread(target=http.serve_forever, args=(0.01,))
        worker.start()
        try:
            base, _, key = http.entry.partition("#")
            headers = {"X-Session": key}
            def call(path, body=None):
                return query(base, "panel", headers, {"path": path, "body": body})["reply"]
            yield SimpleNamespace(app=app, base=base, key=key, call=call, headers=headers)
        finally:
            http.shutdown()
            worker.join()


@pytest.mark.parametrize("lang,reset", [
    ("en", "New conversation"), ("ru", "Новый разговор"),
    ("ja", "新しい会話"), ("zh", "新对话"),
])
def test_standard_web_runs_original_panel(tmp_path, monkeypatch, lang, reset):
    home = tmp_path / "profile"
    monkeypatch.setenv("ELY_HOME", str(home))
    monkeypatch.syspath_prepend(str(home))
    monkeypatch.setattr(LLM, "health", lambda *a: (False, "offline"))
    assert install.main(["--home", str(home), "--yes", "--locale", lang,
                         "--model", "fixture", "--channels", "web"]) == 0
    cfg = Config.load(home / "ely.toml")
    with live(cfg) as c:
        panel = c.app.registry.channels["local_web"]
        with urlopen(c.base) as response:
            page = response.read().decode()
            assert "unsafe-inline" not in response.headers["Content-Security-Policy"].split("script-src")[1].split(";")[0]
        assert 'id="chatgo"' in page and 'id="liveLamp"' in page and 'id="asph"' in page
        assert reset in page and f'<html lang="{lang}">' in page
        assert 'id="picker"' in page and 'onclick="' not in page
        assert c.key not in page and panel.access_key not in page
        assert not panel.server
        assert c.call("/api/chat/job?id=current")["state"] == "none"
        assert c.call("/api/chat/mark")["unified"] is False
        assert "runtime" in c.call("/api/status")
        assert "modules" in query(c.base, "profile", c.headers, {})["reply"]
        assert "rows" in query(c.base, "memory", c.headers, {})["reply"]
        with urlopen(c.base+"static/fonts/unbounded-latin-600-normal.woff2") as font:
            assert font.read(4) == b"wOF2"


def test_original_history_and_reset(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web")
    with live(cfg) as c:
        panel = c.app.registry.channels["local_web"]
        monkeypatch.setattr(c.app.llm, "count", lambda s: (len(s) + 2) // 3)
        monkeypatch.setattr(c.app.llm, "chat", lambda *a, **kw: Reply(content="Ответ", finish="stop"))
        job = c.call("/api/chat/send", {"text": "Проверка"})["job"]
        assert wait_for_web_reply(panel, job)["text"] == "Ответ"
        assert c.call("/api/chat/job?id="+job)["state"] == "done"
        assert panel._agent.session_id == "web-local"
        assert c.call("/api/chat_history") == panel.chat_history()
        assert [r["text"] for r in panel.chat_history()["messages"]] == ["Проверка", "Ответ"]
        c.call("/api/chat/reset", {})
        assert not panel.chat_history()["messages"]


def test_no_workstation_or_mini_access_through_browser(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web")
    with live(cfg) as c:
        for headers, payload, status in [
            ({}, {"path": "/api/chat_history"}, 403),
            (c.headers, {"path": "/api/control", "body": {"action": "model_stop"}}, 400),
            (c.headers, {"path": "/api/chat/unified", "body": {"on": "false"}}, 400),
            (c.headers, {"path": "/api/chat/send", "body": {"text": "ok", "files": [item("one.png", ONE)]}}, 400),
            (c.headers, {"path": "/api/voice/studio"}, 400),
            (c.headers, {"path": "/api/chat/send", "body": {"text": ""}}, 400),
        ]:
            with pytest.raises(HTTPError) as error:
                query(c.base, "panel", headers, payload)
            assert error.value.code == status
        assert not c.app.registry.channels["local_web"]._jobs
    with live(cfg, mini=True) as c:
        with pytest.raises(HTTPError) as error:
            c.call("/api/chat_history")
        assert error.value.code == 404


def test_browser_sharing_requires_owner_pin_for_two_way(linked, monkeypatch):
    from ely.web_panel import dispatch

    transport, panel, _ = linked
    def toggle(on):
        return dispatch(panel, transport.chat, {"path": "/api/chat/unified", "body": {"on": on}})

    assert not panel.unified_on()
    assert toggle(True) == {"available": True, "unified": True, "two_way": True}
    assert not toggle(False)["two_way"]
    monkeypatch.setattr(panel.app.cfg.telegram, "owner_work_chat", "")
    assert toggle(True) == {"available": True, "unified": True, "two_way": False}
    assert not toggle(False)["unified"]


def test_browser_live_controls(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web")
    with live(cfg) as c:
        panel = c.app.registry.channels["local_web"]
        monkeypatch.setattr(panel, "status", lambda: pytest.fail("full workstation diagnostics"))
        assert set(c.call("/api/status")["runtime"]) == {"profile", "queue", "heavy"}
        started, release = threading.Event(), threading.Event()
        def respond(*a, **kw):
            started.set()
            assert release.wait(10)
            return Reply(content="Done", finish="stop")
        monkeypatch.setattr(c.app.llm, "count", lambda s: len(s) // 3)
        monkeypatch.setattr(c.app.llm, "chat", respond)
        job = c.call("/api/chat/send", {"text": "Draft"})["job"]
        try:
            assert started.wait(10)
            assert c.call("/api/chat/job?id=current")["id"] == job
            assert c.call("/api/chat/note", {"text": "Short"})["added"]
            assert c.call("/api/control", {"action": "stop"})["ok"]
        finally:
            release.set()
        assert wait_for_web_reply(panel, job)["stopped"]


def test_browser_history_keeps_file_labels_without_document_text(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web")
    with live(cfg) as c:
        panel = c.app.registry.channels["local_web"]
        monkeypatch.setattr(c.app.llm, "count", lambda s: len(s) // 3)
        monkeypatch.setattr(c.app.llm, "chat", lambda *a, **kw: Reply(content="Read", finish="stop"))
        for name in ("draft.md", "summary.txt"):
            payload = {"text": "Read this", "files": [item(name, b"Only for this request")]}
            result = wait_for_web_reply(panel, c.call("/api/chat/send", payload)["job"])
            assert "Only for this request" not in str(result)
        rows = c.call("/api/chat_history")["messages"]
        assert [row.get("files") for row in rows] == [
            [{"name": "draft.md"}], None, [{"name": "summary.txt"}], None
        ]
        assert "Only for this request" not in str(rows)
        assert "draft.md" not in str(panel.chat_history())
        c.call("/api/chat/reset", {})
        assert not c.call("/api/chat_history")["messages"]


def test_desktop_document_is_a_single_turn_reference(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web")
    with closing(App(cfg)) as app:
        panel = app.registry.channels["local_web"]
        monkeypatch.setattr(app.llm, "count", lambda s: len(s) // 3)
        calls = []

        def answer(messages, **kwargs):
            calls.append(str(messages))
            return Reply(content="Read", finish="stop")

        monkeypatch.setattr(app.llm, "chat", answer)
        doc = tmp_path / "web-a12-0-score.TXT"
        doc.write_text("cadenza817opaque")
        job = {"id": "local", "files": ["score.TXT"], "state": "running"}
        panel._jobs["local"] = job
        panel.chat("Check the score", files=[doc], job=job)
        job["state"] = "done"
        assert "cadenza817opaque" in calls[0]
        question, response = panel.chat_history()["messages"]
        assert question == {"role": "user", "text": "Check the score", "files": [{"name": "score.TXT"}]}
        assert "files" not in response
        assert not app.store.search("cadenza817opaque", scope=panel.owner_scope())
        panel.chat("Next question")
        assert "cadenza817opaque" not in calls[-1]


def test_upload_label_skips_interleaved_message_from_another_scope(tmp_path, monkeypatch):
    from ely.core.loop import Turn

    cfg = prepare(tmp_path, monkeypatch, "local_web")
    with closing(App(cfg)) as app:
        panel = app.registry.channels["local_web"]
        agent = panel._web_agent()

        def interleave(text, **kwargs):
            for scope in ("tg:999", agent.scope):
                app.store.log(panel.WEB_SESSION, "user", text, payload={"history_scope": scope})
            return Turn(text="Read")

        monkeypatch.setattr(agent, "ask", interleave)
        doc = tmp_path / "note.txt"
        doc.write_text("Context")
        job = {"id": "local", "files": ["note.txt"], "state": "running"}
        panel._jobs["local"] = job
        panel.chat("Read this", files=[doc], job=job)
        job["state"] = "done"
        question, = panel.chat_history()["messages"]
        assert question["files"] == [{"name": "note.txt"}]
