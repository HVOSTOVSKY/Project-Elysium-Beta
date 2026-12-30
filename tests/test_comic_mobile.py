"""Run the Mini App against a packaged installation with disposable art and model fixtures."""
import json
import os
import subprocess
import threading
from contextlib import closing, nullcontext
from pathlib import Path

import pytest
from test_workstation_port import auth, prepare

from ely.app import App
from ely.workstation import backend


@pytest.mark.skipif(os.environ.get("ELY_TEST_MINIAPP_BROWSER") != "1", reason="optional Chromium test")
def test_comics_from_miniapp(tmp_path, monkeypatch):
    from PIL import Image

    cfg = prepare(tmp_path, monkeypatch, "telegram local_web miniapp comfyui imagegen")
    cfg.telegram.admin_chats = ["72"]
    with closing(App(cfg)) as app, backend(app):
        studio = app.registry.plugins["imagegen"].instance
        from plugins.imagegen.registry import Entry
        entry = Entry(path="test.safetensors", kind="checkpoints", name="test.safetensors", base="SDXL", title="Test comic")
        monkeypatch.setattr(studio.registry, "models", lambda: [entry])
        monkeypatch.setattr(studio, "_runtime_problem", lambda: "")
        monkeypatch.setattr(studio, "_models_service", lambda: None)
        from plugins.imagegen.comics import batch
        loan = nullcontext()
        loan.taken = False
        monkeypatch.setattr(batch, "VramLoan", lambda *a, **kw: loan)
        image = tmp_path / "frame.png"
        Image.new("RGB", (450, 320), "#675d91").save(image)
        monkeypatch.setattr(studio, "_draw_in", lambda *args, **kwargs: (str(image), ""))
        monkeypatch.setattr(app.llm, "chat_json", lambda m, schema, **kw: {
            "title": "Часы", "place": "Station", "cast": "",
            "panels": [{"shot": "Clock", "line": "Полночь", "change": "", "actors": ""}
                       for _ in range(schema["properties"]["panels"]["minItems"])]})
        with app.registry.services["miniapp"].make(0) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                config = {"url": f"http://127.0.0.1:{server.server_port}/telegram",
                          "init": auth(72)["X-Telegram-Init-Data"], "guest": auth(73)["X-Telegram-Init-Data"]}
                subprocess.run(["node", str(Path(__file__).with_suffix(".cjs"))], check=True,
                               text=True, input=json.dumps(config), timeout=75)
            finally:
                server.shutdown()
                thread.join(5)
