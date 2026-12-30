"""Recover a storyboard in a disposable native window after a failed read."""

import json
import os
import shutil
import subprocess
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread

import pytest

BINARY = os.environ.get("ELYSIUM_TEST_DESKTOP_BINARY")
pytestmark = pytest.mark.skipif(
    not BINARY
    or os.environ.get("ELYSIUM_TEST_VIRTUAL_DISPLAY") != "1"
    or not shutil.which("xdotool"),
    reason="requires a native build and xdotool on a private virtual display",
)


@pytest.mark.parametrize("failed", ["poll", "discard"])
def test_recover_comic_book(tmp_path, failed):
    shelf, interrupted, ready, saved = (Event() for _ in range(4))
    ops = []
    writes = []
    book = {"key": "af" * 7, "title": "Station", "count": 1, "done": 0, "model": "one"}

    class Panel(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, data, status=200):
            raw = json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path.startswith("/api/chat/snapshot"):
                return self.reply(
                    {
                        "revision": "test",
                        "lane": "main",
                        "mark": 0,
                        "unified": False,
                        "messages": [],
                    }
                )
            return self.reply({})

        def do_POST(self):
            data = json.loads(
                self.rfile.read(int(self.headers.get("Content-Length", "0"))) or "{}"
            )
            if data.get("action") != "comic_space":
                return self.reply({})
            op = data["op"]
            ops.append(op)
            if op == "shelf":
                shelf.set()
                return self.reply(
                    {"books": [book], "models": [{"name": "one", "title": "Blue"}]}
                )
            if op == "open":
                if ops.count("open") == 2:
                    interrupted.set()
                    return self.reply({"error": "Connection lost"}, 503)
                if failed == "poll" and not interrupted.is_set():
                    return self.reply(
                        dict(book, busy=True, rev=1, planned=0, frames=[])
                    )
                ready.set()
                return self.reply(
                    dict(
                        book,
                        busy=False,
                        rev=2,
                        planned=1,
                        frames=[
                            {"shot": "Door", "line": "", "page": 1, "ready": False}
                        ],
                    )
                )
            if op == "save":
                writes.append(data)
                saved.set()
            return self.reply({})

    def mouse(*args):
        subprocess.run(["xdotool", *map(str, args)], check=True, timeout=10)

    def click(x, y):
        time.sleep(0.5)
        mouse("mousemove", x, y, "click", 1)

    with ThreadingHTTPServer(("127.0.0.1", 0), Panel) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        cmd = [
            BINARY,
            "--snapshot",
            str(tmp_path / "comics.png"),
            "--at",
            "30000",
            "--page",
            "8",
            "--calm",
            "--snapshot-size",
            "1420x900",
            "--daemon-url",
            f"http://127.0.0.1:{server.server_port}",
        ]
        proc = subprocess.Popen(
            cmd, env=dict(os.environ, ELY_HOME=str(tmp_path), ELY_LOCALE="ru")
        )
        try:
            mouse("search", "--sync", "--onlyvisible", "--pid", proc.pid)
            click(1060, 105)
            assert shelf.wait(4), ops
            click(192, 209)
            if failed == "poll":
                assert interrupted.wait(5), ops
                assert ready.wait(8), (
                    "The open book stopped polling after a single failure"
                )
                assert ops == ["shelf", "open", "open", "open"]
            else:
                assert ready.wait(4), ops
                click(1080, 271)
                time.sleep(0.4)
                point = subprocess.check_output(
                    ["xdotool", "getmouselocation", "--shell"], text=True, timeout=5
                )
                mouse("windowfocus", "--sync", point.split("WINDOW=")[-1].strip())
                mouse("type", "--delay", 35, "Draft")
                click(830, 832)
                assert interrupted.wait(4), ops
                click(966, 832)
                assert saved.wait(3), "Failed discard removed the unsaved draft"
                assert writes[0]["rev"] == 2 and "Draft" in writes[0]["shot"]
                assert ops == ["shelf", "open", "open", "save"]
        finally:
            proc.terminate()
            proc.wait(timeout=6)
            server.shutdown()
