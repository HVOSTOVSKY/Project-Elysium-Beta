"""Use the installed Mini App, with a simulated timeout and a stub model."""

import json
import os
import subprocess
import threading
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import pytest
from test_workstation_port import auth, prepare

from ely.app import App
from ely.workstation import backend


@pytest.mark.skipif(
    os.environ.get("ELY_TEST_MINIAPP_BROWSER") != "1", reason="optional Chromium test"
)
@pytest.mark.parametrize(
    "scenario", ["gateway", "stalled", "overlap", "controls", "expired"]
)
def test_prompt_reconnect_and_manual_changes(tmp_path, monkeypatch, scenario):
    with patch("time.time", return_value=1000):
        expired = auth(72)["X-Telegram-Init-Data"]
    cfg = prepare(tmp_path, monkeypatch, "telegram local_web miniapp comfyui imagegen")
    cfg.telegram.admin_chats = ["72"]
    with closing(App(cfg)) as app, backend(app):
        studio = app.registry.plugins["imagegen"].instance
        from plugins.imagegen.registry import Entry

        entry = Entry(
            path="demo.safetensors",
            kind="checkpoints",
            name="demo.safetensors",
            base="SDXL",
            title="Demo",
        )
        monkeypatch.setattr(studio.registry, "models", lambda: [entry])
        calls = []

        def assist(data):
            calls.append(data["ask"])
            return {"prompt": "harbor at sunset", "negative": "fog"}

        monkeypatch.setattr(studio, "_api_assist", assist)
        with app.registry.services["miniapp"].make(0) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                config = {
                    "expired": expired,
                    "url": f"http://127.0.0.1:{server.server_port}/telegram",
                    "scenario": scenario,
                    "init": auth(72)["X-Telegram-Init-Data"],
                }
                subprocess.run(
                    ["node", str(Path(__file__).with_suffix(".cjs"))],
                    check=True,
                    text=True,
                    input=json.dumps(config),
                    timeout=55,
                )
            finally:
                server.shutdown()
                thread.join(5)
        assert calls == (["Море", "Маяк"] if scenario == "gateway" else ["Море"])
