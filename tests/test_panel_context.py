"""Panel history and model context follow the selected conversation."""

import pytest
from test_telegram_shared_history import ask, history
from test_telegram_shared_history import linked as linked

from ely.kernel.journal import Journal


def test_first_link_does_not_import_private_panel_prompt(linked):
    t, panel, model = linked
    panel.chat("unshared-draft-992")
    assert panel.set_unified(True)["unified"]
    ask(t, 1, "first-linked-message")
    assert "unshared-draft-992" not in str(model.call_args)
    assert history(panel) == ["first-linked-message", "Filed"]


def test_switch_returns_to_each_conversation(linked):
    t, panel, model = linked
    panel.chat("private-lane-551")
    panel.set_unified(True)
    panel.chat("linked-lane-882")
    ask(t, 1, "follow-up-774")
    assert "linked-lane-882" in str(model.call_args)
    panel.set_unified(False)
    panel.chat("private-continuation")
    assert "linked-lane-882" not in str(model.call_args)
    assert "follow-up-774" not in str(model.call_args)
    assert "private-lane-551" in str(model.call_args)
    assert history(panel) == ["private-lane-551", "Filed", "private-continuation", "Filed"]
    panel.set_unified(True)
    assert history(panel) == ["linked-lane-882", "Filed", "follow-up-774", "Filed"]


def test_new_conversation_only_resets_the_selected_history(linked):
    t, panel, model = linked
    panel.chat("keep-in-panel")
    panel.set_unified(True)
    ask(t, 1, "reset-together")
    panel.chat_reset()
    assert history(panel) == []
    panel.set_unified(False)
    assert history(panel) == ["keep-in-panel", "Filed"]
    panel.chat_reset()
    panel.chat("new-panel")
    assert "keep-in-panel" not in str(model.call_args)
    panel.set_unified(True)
    ask(t, 2, "new-shared")
    assert "reset-together" not in str(model.call_args)
    assert "new-panel" not in str(model.call_args)
    assert history(panel) == ["new-shared", "Filed"]


def test_restore_old_database_without_replaying_unattributed_tools(linked):
    t, panel, model = linked
    store = panel.app.store
    store.open_session("web-local", scope="web:local")
    store.log("web-local", "user", "local-legacy")
    store.log("web-local", "user", "shared-legacy", payload={"history_scope": "tg:72"})
    old = Journal(panel.app.cfg.paths.home, "web-local")
    old.write("message", message={"role": "user", "content": "mixed-unscoped-context"})
    panel.set_unified(True)
    ask(t, 1, "shared-after-upgrade")
    assert "mixed-unscoped-context" not in str(model.call_args)
    assert "shared-legacy" in str(model.call_args)
    assert "local-legacy" not in str(model.call_args)
    assert old.path.is_file()
    panel.set_unified(False)
    panel.chat("after-upgrade")
    assert "local-legacy" in str(model.call_args)
    assert "shared-legacy" not in str(model.call_args)


def test_previous_tab_cannot_send_or_reset_after_link_change(linked):
    from ely.web_panel import dispatch

    t, panel, model = linked
    revision = dispatch(panel, t.chat, {"path": "/api/chat/mark"})["revision"]
    panel.set_unified(True)
    ask(t, 1, "shared conversation")
    for path, body in (("send", {"text": "private draft"}), ("reset", {}), ("unified", {"on": False})):
        with pytest.raises(ValueError, match="conversation"):
            dispatch(panel, t.chat, {"path": "/api/chat/" + path, "body": body, "revision": revision})
    assert history(panel) == ["shared conversation", "Filed"]
    assert model.call_count == 1
    panel.set_unified(False)
    with pytest.raises(ValueError, match="conversation"):
        dispatch(panel, t.chat, {"path": "/api/chat/send", "body": {"text": "stale"}, "revision": revision})


def test_private_job_and_notes_are_not_shared(linked):
    from unittest.mock import Mock

    _, panel, _ = linked
    agent = panel._web_agent()
    agent.add_note = Mock(return_value=True)
    panel._jobs["pending"] = {"id": "pending", "state": "running", "_chat_scope": "web:local",
                              "feed_from": 0, "started": 1, "finished": 0, "question": "private"}
    panel.set_unified(True)
    agent.busy = True
    try:
        assert panel.chat_job("current") == {"state": "none"}
        with pytest.raises(ValueError):
            panel.chat_job("pending")
        assert not panel.chat_note("wrong chat")["added"]
        with pytest.raises(ValueError):
            panel.chat_send("a different chat")
        agent.add_note.assert_not_called()
    finally:
        agent.busy = False
        panel._jobs.clear()


def test_legacy_telegram_alias_is_only_visible_when_linked(linked):
    _, panel, _ = linked
    store = panel.app.store
    store.open_session("web-local", scope="telegram:72")
    store.log("web-local", "user", "migrated")
    assert history(panel) == []
    panel.set_unified(True)
    assert history(panel) == ["migrated"]
    panel.chat_reset()
    assert history(panel) == []


def test_finished_job_does_not_collect_later_tools_from_another_chat(linked):
    from test_workstation_port import wait_for_web_reply

    _, panel, model = linked
    reply = model.return_value

    def during(*args, **kwargs):
        panel.feed.add("tool.start", session=panel.WEB_SESSION, about="first action")
        return reply

    model.side_effect = during
    first = panel.chat_send("local")["job"]
    wait_for_web_reply(panel, first)
    panel.set_unified(True)
    panel.feed.add("tool.start", session=panel.WEB_SESSION, about="later action")
    panel.set_unified(False)
    assert [e["about"] for e in panel.chat_job(first)["events"]] == ["first action"]


def test_media_from_new_scope_cannot_join_inflight_private_job(linked, tmp_path, monkeypatch):
    _, panel, _ = linked
    image = tmp_path / "other.png"
    image.write_bytes(b"placeholder")
    monkeypatch.setattr(panel, "_out_dir", lambda: tmp_path)
    panel._jobs["pending"] = {"state": "running", "_chat_scope": "web:local"}
    try:
        panel.set_unified(True)
        panel.on_media_ready({"scope": "tg:72", "paths": [str(image)]})
        assert "images" not in panel._jobs["pending"]
    finally:
        panel._jobs.clear()


def test_linked_panel_cannot_open_or_extend_a_private_offer(linked, tmp_path):
    _, panel, _ = linked
    path = tmp_path / "draft.txt"
    path.write_bytes(b"private")
    job = {"id": "pending", "state": "running", "_chat_scope": "web:local"}
    panel._jobs["pending"] = job
    try:
        panel.on_file_offer({"job_id": "pending", "path": str(path)})
        ((_, key),) = job["offered"]
        assert panel.offered_bytes(key)[0] == b"private"
        panel.set_unified(True)
        assert panel.offered_bytes(key) is None
        panel.on_file_offer({"job_id": "pending", "path": str(path)})
        assert len(job["offered"]) == 1
        panel.set_unified(False)
        assert panel.offered_bytes(key)[0] == b"private"
    finally:
        panel._jobs.clear()
