"""Check attachment validation and snapshot compatibility at panel boundaries."""

from contextlib import closing
from threading import Lock
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.error import HTTPError

import pytest
from test_workstation_port import prepare, query

from ely.app import App
from ely.workstation import backend
from modules.communications.local_web.plugin import LocalWebPlugin


def test_local_job_rejects_damaged_file_before_link_lookup(tmp_path):
    panel = LocalWebPlugin()
    panel.ctx = SimpleNamespace(
        cfg=SimpleNamespace(paths=SimpleNamespace(scratch=tmp_path))
    )
    panel._jobs_lock = Lock()
    panel._jobs = {}
    panel.owner_scope = lambda: "web:local"
    panel.mirror_epoch = Mock(side_effect=AssertionError("unexpected Telegram lookup"))
    with pytest.raises(ValueError):
        panel.chat_send("Check", [{"name": "a.png", "data": "@@@"}])
    assert not panel._jobs
    panel.mirror_epoch.assert_not_called()


def test_both_dashboard_routes_retain_access_control_and_feed_position(
    tmp_path, monkeypatch
):
    cfg = prepare(tmp_path, monkeypatch, "local_web")
    with closing(App(cfg)) as app, backend(app) as env:
        base = "http://127.0.0.1:" + env["ELY_WORKSTATION_PORT"]
        headers = {"Origin": base, "X-Elysium-Key": env["ELY_WORKSTATION_KEY"]}
        channel = app.registry.channels["local_web"]
        monkeypatch.setattr(
            channel, "live_feed", lambda after: {"after": after, "events": []}
        )
        for view in ("dashboard", "home"):
            route = f"/api/{view}/snapshot?after=45"
            with pytest.raises(HTTPError) as error:
                query(base, route, {})
            assert error.value.code == 403
            payload = query(base, route, headers)
            assert payload["feed"]["after"] == "45"
            assert set(payload) == {"feed", "status", "pulse", "today", "avatar"}
