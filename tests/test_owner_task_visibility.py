"""Check the installed task list against a running bot's private work queue."""

from contextlib import closing
from unittest.mock import Mock

import pytest
from test_owner_work import PLAN
from test_workstation_port import prepare

from ely.app import App
from ely.channels import Transport
from ely.conversation import Conversations


def test_telegram_task_controls_follow_current_private_bot(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web telegram goals verify")
    cfg.telegram.enabled = True
    cfg.telegram.admin_chats = ["72", "73"]
    cfg.telegram.owner_work_chat = "72"
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        panel = app.registry.channels["local_web"]
        work = app.registry.plugins["goals"].instance.work
        remote = Mock(side_effect=AssertionError("unexpected network"))
        client = Transport(chat, "telegram", {"users": [72, 73]}, "fixture", remote)
        session = client.inbox.work_session("72")
        key = work.create(session, "telegram:72", "private", PLAN, origin="telegram")["id"]
        wrong_bot = work.create("old-72", "telegram:72", "other", PLAN, origin="telegram")["id"]
        work.create(client.inbox.work_session("73"), "telegram:73", "guest", PLAN, origin="telegram")
        work.create("telegram:72", "telegram:72", "legacy", PLAN, origin="telegram")
        owner = {"user": {"id": 72}, "role": "admin", "owner": True}
        pause = {"action": "pause", "id": key, "status": "active"}

        def cards():
            shown = panel.work_list()["work"]
            assert panel.telegram_home(owner, {})["work"] == shown
            return [row["id"] for row in shown]

        assert cards() == []
        with client.inbox.worker():
            assert client.inbox.work_allowed("72")
            assert cards() == [key]
            assert panel.telegram_call("POST", "work", owner, dict(pause, id=wrong_bot))[0] == 400
            cfg.telegram.token = "changed"
            assert cards() == []
            with pytest.raises(ValueError):
                panel.work_action(pause)
            cfg.telegram.token = "fixture"
            cfg.telegram.owner_work_chat = ""
            assert cards() == []
            with pytest.raises(ValueError):
                panel.work_action(pause)
            cfg.telegram.owner_work_chat = "72"
            assert panel.telegram_call("POST", "work", owner, pause)[0] == 200
            assert work.get(key)["status"] == "paused"
            assert cards() == [key]
            cfg.telegram.admin_chats.reverse()
            assert cards() == []
            cfg.telegram.admin_chats.reverse()
        assert cards() == []
        assert work.get(wrong_bot)["status"] == "active"
        remote.assert_not_called()
