"""Check local panel memory and user-visible history through the browser API."""

from urllib.error import HTTPError

import pytest
from test_web_panel import live
from test_workstation_port import prepare, query, wait_for_web_reply

from ely.core.llm import Reply


def memory(c, **payload):
    return query(c.base, "memory", c.headers, payload)["reply"]


def test_active_memory_and_separate_profile(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web memory")
    with live(cfg) as c:
        store = c.app.store
        scope = c.app.registry.channels["local_web"]._web_agent().scope
        store.add_candidate("Web entry", scope=scope)
        store.add_candidate("Terminal entry", scope="default")
        store.add_candidate("Unrelated", scope="telegram:99")
        page = memory(c, source="current")
        assert [item["value"] for item in page["rows"]] == ["Web entry"]
        assert page["source"] == "web" and page["sources"] == ["web", "profile"]
        row = page["rows"][0]
        decision = {"kind": "candidates", "action": "accept", "id": row["id"], "revision": row["revision"]}
        with pytest.raises(HTTPError) as stale:
            memory(c, source="profile", **decision)
        assert stale.value.code == 409
        assert memory(c, source="web", **decision)["counts"]["facts"] == 1
        assert store.facts(scope=scope)[0].text == "Web entry"
        assert memory(c, source="profile")["rows"][0]["value"] == "Terminal entry"
        assert memory(c)["rows"][0]["value"] == "Terminal entry"
        for source in ("telegram:99", "tg:72", "web:guest", "default", "", ["web"]):
            with pytest.raises(HTTPError) as denied:
                memory(c, source=source)
            assert denied.value.code == 403
        assert not store.facts(scope="default") and not store.facts(scope="telegram:99")


def test_shared_panel_checks_authorization_on_every_decision(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web memory telegram")
    cfg.telegram.enabled = True
    cfg.telegram.admin_chats = ["72", "73"]
    cfg.telegram.owner_work_chat = "72"
    with live(cfg) as c:
        panel = c.app.registry.channels["local_web"]
        store = c.app.store
        for scope in ("web:local", "default", "tg:72", "tg:73", "telegram:72", "telegram:73"):
            store.add_candidate("Test " + scope, scope=scope)
        assert c.call("/api/chat/unified", {"on": True})["two_way"]
        page = memory(c, source="current")
        assert [r["value"] for r in page["rows"]] == ["Test " + panel._web_agent().scope]
        assert page["source"] == "linked" and page["sources"] == ["linked", "web", "profile"]
        assert memory(c, source="web")["rows"][0]["value"] == "Test web:local"
        row = page["rows"][0]
        decision = {"kind": "candidates", "action": "accept", "id": row["id"], "revision": row["revision"]}
        assert not c.call("/api/chat/unified", {"on": False})["unified"]
        with pytest.raises(HTTPError) as stale:
            memory(c, source="linked", **decision)
        assert stale.value.code == 409
        assert memory(c, source="current")["source"] == "web"
        assert store.candidates(scope="tg:72") and not store.facts(scope="tg:72")
        assert c.call("/api/chat/unified", {"on": True})["two_way"]
        assert memory(c, source="linked", **decision)["counts"]["facts"] == 1
        assert store.facts(scope="tg:72")[0].text == "Test tg:72"
        assert not store.facts(scope="telegram:72")
        cfg.telegram.admin_chats = ["73"]
        assert memory(c, source="current")["source"] == "web"
        with pytest.raises(HTTPError) as detached:
            memory(c, source="linked", kind="facts")
        assert detached.value.code == 409


def test_basic_browser_cannot_select_panel_memory(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "memory")
    with live(cfg) as c:
        c.app.store.add_fact("Only in panel", scope="web:local")
        c.app.store.add_fact("Local profile", scope="default")
        page = memory(c, source="current")
        assert page["source"] == "profile" and page["sources"] == ["profile"]
        assert page["rows"][0]["value"] == "Local profile"
        with pytest.raises(HTTPError) as denied:
            memory(c, source="web")
        assert denied.value.code == 403


def test_history_shows_original_request_without_turn_instructions(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web")
    with live(cfg) as c:
        panel = c.app.registry.channels["local_web"]
        sent = []

        def enrich(ev):
            ev.data["text"] = "[context]\n" + ev.get("text") + "\n[PRIVATE_WORKFLOW_531]"

        def answer(messages, **kwargs):
            sent.append(str(messages))
            return Reply(content="OK", finish="stop")

        c.app.bus.on("turn.start", enrich, owner="fixture")
        monkeypatch.setattr(c.app.llm, "count", lambda s: len(s) // 3)
        monkeypatch.setattr(c.app.llm, "chat", answer)
        prompts = ["Prepare the slides", "[Intro]\nKeep these lines\n[Outro]"]
        for text in prompts:
            job = c.call("/api/chat/send", {"text": text})["job"]
            assert wait_for_web_reply(panel, job)["text"] == "OK"
        assert sent and all("PRIVATE_WORKFLOW_531" in turn for turn in sent)
        rows = c.call("/api/chat_history")["messages"]
        assert [row["text"] for row in rows if row["role"] == "user"] == prompts
        assert "PRIVATE_WORKFLOW_531" not in str(rows)


def panel_rows(store, scope, value, count=4):
    store.open_session("web-local", scope=scope)
    for index in range(count):
        store.log("web-local", "user" if index % 2 == 0 else "assistant",
                  f"{value} {index}", payload={"history_scope": scope})


def test_search_is_scoped_by_message_when_panel_owner_mode_changes(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web memory")
    with live(cfg) as c:
        from plugins.memory.retrieve import recent_lines

        store = c.app.store
        panel_rows(store, "web:local", "studioquartz")
        panel_rows(store, "tg:72", "rivertulip")
        store.log("web-local", "user", "oldprofile")
        store.open_session("web-guest", scope="web:guest")
        store.log("web-guest", "user", "guestnote", payload={"history_scope": "tg:72"})
        assert not store.search("rivertulip", scope="web:local")
        assert store.search("rivertulip", scope="tg:72")
        assert store.search("oldprofile", scope="web:local")
        assert store.admin_search_all_scopes("rivertulip")[0]["scope"] == "tg:72"
        assert not store.search("guestnote", scope="tg:72")
        assert store.search("guestnote", scope="web:guest")
        for scope, shown, hidden in [("web:local", "studioquartz", "rivertulip"),
                                     ("tg:72", "rivertulip", "studioquartz")]:
            text = recent_lines("что было в последний раз", store.db, scope, 20)
            assert shown in text and hidden not in text


def test_panel_summary_and_claims_do_not_cross_memory_sources(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web memory")
    with live(cfg) as c:
        import sys

        memory_plugin = c.app.registry.plugins["memory"].instance
        plugin = sys.modules[type(memory_plugin).__module__]
        store = c.app.store
        digests, claims = [], []
        monkeypatch.setattr(plugin, "NEW_SINCE_DIGEST", 3)
        monkeypatch.setattr(memory_plugin, "_ask_model", lambda text: digests.append(text) or {"summary": text})
        monkeypatch.setattr(memory_plugin, "_maybe_persona", lambda *a: None)
        monkeypatch.setattr(memory_plugin, "build_scenes", lambda *a: None)
        monkeypatch.setattr(memory_plugin, "_index_new", lambda: "")
        monkeypatch.setattr(plugin, "harvest", lambda client, text, **kw: claims.append(text) or [])
        panel_rows(store, "web:local", "amber", 2)
        panel_rows(store, "tg:72", "pearl")
        memory_plugin.memory_digest()
        assert not store.episodes(scope="web:local")
        assert len(digests) == 1 and "pearl" in digests[0] and "amber" not in digests[0]
        assert len(claims) == 1 and "pearl" in claims[0] and "amber" not in claims[0]
        panel_rows(store, "web:local", "opal", 2)
        memory_plugin.memory_digest()
        assert len(claims) == 2 and "amber" in claims[1] and "pearl" not in claims[1]
        assert len(digests) == 2 and "opal" in digests[1] and "pearl" not in digests[1]
        for scope, expected in (("web:local", "amber"), ("tg:72", "pearl")):
            rows = store.episodes(scope=scope)
            assert len(rows) == 1 and expected in rows[0]["summary"]
            assert rows[0]["session_id"] == "web-local"
        assert not memory_plugin._pending()
        assert not memory_plugin._harvest_pending()


def test_legacy_progress_and_model_retry(tmp_path, monkeypatch):
    import sys

    cfg = prepare(tmp_path, monkeypatch, "local_web memory")
    with live(cfg) as c:
        store = c.app.store
        mem = c.app.registry.plugins["memory"].instance
        plugin = sys.modules[type(mem).__module__]
        monkeypatch.setattr(plugin, "NEW_SINCE_DIGEST", 3)
        monkeypatch.setattr(mem, "_index_new", lambda: "")
        monkeypatch.setattr(mem, "build_scenes", lambda *a: None)
        monkeypatch.setattr(mem, "_maybe_persona", lambda *a: None)
        harvested = []
        monkeypatch.setattr(plugin, "harvest", lambda client, text, **kw: harvested.append(text) or [])
        panel_rows(store, "web:local", "completed")
        panel = c.app.registry.channels["local_web"]
        mem._harvest_mark("web-local")
        mem._set_harvest_mark("web-local", panel.unified_mark())
        panel_rows(store, "tg:72", "oldclaim")
        store.db.execute("INSERT INTO digest_marks VALUES(?,?,?,?)",
                         ("web-local", panel.unified_mark(), "done", 123))
        store.db.commit()
        assert not mem._pending()
        mem.memory_digest()
        assert len(harvested) == 1 and "oldclaim" in harvested[0] and "completed" not in harvested[0]
        assert not mem._harvest_pending()
        panel_rows(store, "tg:72", "newclaim")
        panel_rows(store, "web:local", "draft")
        monkeypatch.setattr(mem, "_ask_model", lambda text: None)
        mem.memory_digest()
        assert len(mem._pending()) == 2
        assert not store.episodes(scope="web:local")
        assert len(harvested) == 1

        def timed_out(text):
            raise TimeoutError("fixture timeout")

        monkeypatch.setattr(mem, "_ask_model", timed_out)
        mem.memory_digest()
        assert len(mem._pending()) == 2
        monkeypatch.setattr(mem, "_ask_model", lambda text: {"summary": text})
        report = mem.memory_digest()
        assert "tg:72" not in report
        assert not mem._pending() and not mem._harvest_pending()
        assert len(harvested) == 3
        for scope, term in [("tg:72", "newclaim"), ("web:local", "draft")]:
            rows = store.episodes(scope=scope)
            assert len(rows) == 1 and term in rows[0]["summary"]
            assert "completed" not in str(rows) and "oldclaim" not in str(rows)


def test_history_does_not_store_secrets_or_image_recovery_instructions(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web")
    cfg.model.vision = True
    with live(cfg) as c:
        from test_web_attachments import ONE, item

        panel = c.app.registry.channels["local_web"]
        monkeypatch.setattr(c.app.llm, "count", lambda text: len(text) // 3)
        monkeypatch.setattr(c.app.llm, "chat", lambda *a, **kw: Reply(content="OK", finish="stop"))
        request = {"text": "Check sk-" + "F" * 22, "files": [item("frame.jpg", ONE)]}
        job = c.call("/api/chat/send", request)["job"]
        assert wait_for_web_reply(panel, job)["text"] == "OK"
        shown = c.call("/api/chat_history")["messages"][0]
        assert shown["text"] == "Check sk-***"
        assert shown["files"] == [{"name": "frame.jpg"}]
        assert "F" * 22 not in str(c.app.store.transcript("web-local"))
