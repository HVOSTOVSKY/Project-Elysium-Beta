"""Run the installed Matrix client twice against local HTTP fixtures."""

import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[2]


def test_sync_gap_and_unconfirmed_delivery_survive_serve_restart(tmp_path):
    home = tmp_path / "Profile 聊天"
    room, user = "!blue:example.test", "@river:example.test"
    sent, turns, errors = [], [], []
    failed, complete = threading.Event(), threading.Event()

    def message(key):
        return {
            "type": "m.room.message",
            "sender": user,
            "event_id": "$" + key,
            "content": {"msgtype": "m.text", "body": key},
        }

    class Server(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def answer(self, body):
            data = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            req = urlsplit(self.path)
            if req.path.endswith("/models"):
                self.answer({"data": [{"id": "demo"}]})
                return
            if self.headers.get("Authorization") != "Bearer local-fixture":
                errors.append("credentials")
            params = parse_qs(req.query)
            if req.path.endswith("/sync"):
                since = params.get("since")
                if not since:
                    self.answer(
                        {
                            "next_batch": "start",
                            "rooms": {
                                "join": {
                                    room: {
                                        "timeline": {
                                            "events": [message("ignored-history")]
                                        }
                                    }
                                }
                            },
                        }
                    )
                elif since == ["start"]:
                    self.answer(
                        {
                            "next_batch": "new",
                            "rooms": {
                                "join": {
                                    room: {
                                        "timeline": {
                                            "limited": True,
                                            "prev_batch": "edge",
                                            "events": [message("latest")],
                                        }
                                    }
                                }
                            },
                        }
                    )
                else:
                    complete.set()
                    self.answer({"next_batch": "new"})
            elif req.path.endswith("/messages"):
                if params.get("from") != ["start"] or params.get("to") != ["edge"]:
                    errors.append("page")
                self.answer({"chunk": [message("earlier")]})
            else:
                errors.append(req.path)
                self.send_error(404)

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.headers.get("Authorization"):
                errors.append("token sent to model")
            text = next(
                m["content"] for m in reversed(data["messages"]) if m["role"] == "user"
            )
            turns.append(text)
            self.answer(
                {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "Reply " + str(len(turns)),
                            },
                            "finish_reason": "stop",
                        }
                    ]
                }
            )

        def do_PUT(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            sent.append((self.path, data["body"]))
            if len(sent) == 1:
                self.answer({})
                failed.set()
                return
            self.answer({"event_id": "$reply" + str(len(sent))})

    env = dict(
        os.environ,
        HOME=str(tmp_path),
        ELY_HOME=str(home),
        ELY_MATRIX_TOKEN="local-fixture",
    )
    with ThreadingHTTPServer(("127.0.0.1", 0), Server) as server:
        url = f"http://127.0.0.1:{server.server_port}"
        subprocess.run(
            [
                sys.executable,
                "-B",
                "install.py",
                "--home",
                str(home),
                "--yes",
                "--locale",
                "en",
                "--inference",
                "lmstudio",
                "--url",
                url,
                "--model",
                "demo",
                "--modules",
                "core",
                "--channels",
                "matrix",
                "--matrix-url",
                url,
                "--matrix-users",
                user,
                "--matrix-rooms",
                room,
            ],
            env=env,
            cwd=ROOT,
            check=True,
            timeout=60,
        )
        worker = threading.Thread(
            target=server.serve_forever, args=(0.02,), daemon=True
        )
        worker.start()
        try:
            for ready in (failed, complete):
                process = subprocess.Popen(
                    [sys.executable, "-B", str(home / "run.py"), "serve"],
                    cwd=tmp_path,
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                )
                try:
                    ready.wait(12)
                finally:
                    process.terminate()
                    try:
                        out, _ = process.communicate(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                        raise
                assert ready.is_set(), (out[-400:], turns, sent, errors)
        finally:
            server.shutdown()
            worker.join()
    assert not errors
    assert len(turns) == 2 and "earlier" in turns[0] and "latest" in turns[1]
    assert len(sent) == 3 and sent[0] == sent[1] and sent[0][0] != sent[2][0]
    assert [v for _, v in sent] == ["Reply 1", "Reply 1", "Reply 2"]
