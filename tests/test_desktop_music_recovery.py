"""Drive normal DAW edits during a temporary storage outage on a disposable desktop."""

import json
import os
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

BINARY = os.environ.get("ELYSIUM_TEST_DAW_BINARY")
pytestmark = pytest.mark.skipif(
    not BINARY or os.environ.get("ELYSIUM_TEST_VIRTUAL_DISPLAY") != "1",
    reason="requires a native build on an isolated virtual display",
)


@pytest.mark.parametrize("changed", ["created", "updated", None])
def test_pending_open_then_edit_offline(tmp_path, changed):
    score = {
        "id": "quay",
        "title": "Quay",
        "tempo": 122,
        "tracks": [],
        "created": 100,
        "updated": 200,
    }
    draft = dict(score, tempo=158)
    if changed:
        draft[changed] -= 1
    folder = tmp_path / "music" / "pending"
    folder.mkdir(parents=True)
    saved = folder / "quay.json"
    saved.write_text(json.dumps({"id": "quay", "at": 201, "piece": draft}))
    writes = []

    class LocalPanel(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, code, data):
            raw = json.dumps(data).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path == "/api/music/piece?id=quay":
                self.reply(200, {"piece": score})
            else:
                self.reply(200, {})

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            if self.path == "/api/music":
                data = json.loads(body)
                if data.get("action") == "save":
                    writes.append(data["piece"])
            self.reply(503, {"error": "offline"})

    shot = tmp_path / "studio.png"
    with ThreadingHTTPServer(("127.0.0.1", 0), LocalPanel) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            subprocess.run(
                [
                    BINARY,
                    "--snapshot",
                    str(shot),
                    "--at",
                    "4900",
                    "--daemon-url",
                    f"http://127.0.0.1:{server.server_port}",
                    "--music",
                    "quay",
                    "--daw-do",
                    "a:pat-add",
                ],
                env={**os.environ, "ELY_HOME": str(tmp_path)},
                timeout=35,
                check=True,
            )
        finally:
            server.shutdown()
            worker.join()

    assert shot.stat().st_size > 10_000
    assert writes[0] == draft
    edit = writes[-1]
    assert edit["patterns"]
    assert edit["tempo"] == (122 if changed else 158)
    assert edit["created"] == score["created"] and edit["updated"] == score["updated"]
    assert json.loads(saved.read_text())["piece"] == edit
    archived = [
        json.loads(p.read_text())["piece"] for p in folder.glob("*.rejected.json")
    ]
    assert archived == ([draft] if changed else [])
