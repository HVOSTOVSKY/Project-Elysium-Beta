"""Exercise the installed CLI across processes with deterministic local model endpoints."""

import json
import shutil
import sqlite3
import subprocess
import sys
import threading
from collections import deque
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from test_owner_work import PLAN

import install


@pytest.mark.skipif(not shutil.which("bwrap"), reason="Requires the Linux code sandbox")
@pytest.mark.parametrize("offline", [False, True])
def test_installed_assignment_roundtrip(tmp_path, monkeypatch, offline):
    home = tmp_path / "Профиль 家"
    monkeypatch.setenv("ELY_HOME", str(home))
    root = home / "sandbox" / "arithmetic"
    calls = deque()
    requests = []
    failures = []
    reviews = []
    summaries = []
    first = "def negate(a):\n    return a\n"
    fixed = "def negate(a):\n    return -a\n"

    def handle(body):
        model = body["model"]
        schema = (
            body.get("response_format", {}).get("json_schema", {}).get("schema", {})
        )
        requests.append(
            (model, list(schema.get("properties", {})), body.get("stream", False))
        )
        if model == "builder":
            assert len(body["messages"]) == 2
            packet = json.loads(body["messages"][1]["content"])
            assert set(packet["files"]) == {"negate.py", "architecture.md"}
            previous = packet["files"]["negate.py"] or ""
            return {
                "summary": "Negate",
                "edits": [
                    {
                        "path": "negate.py",
                        "old": previous,
                        "new": fixed if previous else first,
                    }
                ],
            }
        assert model == "owner"
        if body["messages"][0]["content"].startswith(
            "Summarize the completed conversation"
        ):
            text = body["messages"][-1]["content"]
            summaries.append(text)
            assert text.count("Verified negation.") == 1
            assert "Implement negate, use the coder." in text
            assert "goal_project_check" not in text and "goal_status" not in text
            return {
                "summary": "Negation verified",
                "title": "Negate",
                "outcome": "done",
            }
        if "kind" in schema.get("properties", {}):
            if reviews:
                return {"kind": "resume"}
            return dict(
                PLAN,
                code_route="explicit",
                workflow="engineering",
                title="Negate",
                requirements=["Return the opposite integer."],
                steps=["Implement", "Review"],
            )
        if "complete" in schema.get("properties", {}):
            text = body["messages"][-1]["content"]
            reviews.append(text)
            assert (first if len(reviews) == 1 else fixed) in text
            return {
                "complete": True,
                "findings": [
                    {"severity": "important", "detail": "Negating 4 should yield -4."}
                ]
                if len(reviews) == 1
                else [],
            }
        if calls:
            name, args = calls.popleft()
            assert name in {x["function"]["name"] for x in body.get("tools", ())}, name
            return [
                {
                    "type": "function",
                    "id": f"t{len(requests)}",
                    "index": 0,
                    "function": {"name": name, "arguments": json.dumps(args)},
                }
            ]
        return (
            "Verified negation."
            if offline or len(reviews) == 2
            else "Checking the sign."
        )

    class Handler(BaseHTTPRequestHandler):
        def send_json(self, value):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(value).encode())

        def do_GET(self):
            self.send_json(
                {"status": "ok", "data": [{"id": "owner"}, {"id": "builder"}]}
            )

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if not self.path.endswith("/chat/completions"):
                self.send_error(404)
                return
            if offline and body["model"] == "builder":
                requests.append(("builder", [], False))
                self.send_error(503, "Model offline")
                return
            try:
                result = handle(body)
            except Exception as error:
                failures.append(repr(error))
                self.send_error(400)
                return
            message = {"role": "assistant"}
            if isinstance(result, list):
                message.update(tool_calls=result, content="")
            else:
                message["content"] = (
                    result if isinstance(result, str) else json.dumps(result)
                )
            choice = {
                "finish_reason": "tool_calls" if isinstance(result, list) else "stop"
            }
            if body.get("stream"):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                choice["delta"] = message
                self.wfile.write(
                    (
                        "data: "
                        + json.dumps({"choices": [choice]})
                        + "\n\ndata: [DONE]\n\n"
                    ).encode()
                )
            else:
                choice["message"] = message
                self.send_json({"choices": [choice]})

    def launch(*args, stdin=""):
        result = subprocess.run(
            [sys.executable, "-I", "-B", str(home / "run.py"), *args],
            cwd=tmp_path,
            input=stdin,
            text=True,
            capture_output=True,
            timeout=55,
        )
        assert not failures, (failures, requests, result.stdout[-600:])
        assert result.returncode == 0, (result.stderr, result.stdout)
        return result.stdout

    def state(status):
        with closing(sqlite3.connect(home / "ely.db")) as db:
            (row,) = db.execute(
                "SELECT id,status,work_origin,work_token,work_quality FROM goals WHERE work_session='default'"
            ).fetchall()
            assert row[1:4] == (status, "local", "")
            assert db.execute(
                "SELECT COUNT(*) FROM messages WHERE session_id='default' AND role='assistant' AND content='Verified negation.'"
            ).fetchone()[0] == int(status == "done")
            if offline:
                assert "review" not in json.loads(row[4])
                assert status == "blocked"
                return row[0]
            report = json.loads(row[4])["review"]
            assert report["ok"] is (status == "done")
            return row[0]

    def stage(key):
        return (
            "goal_project_stage",
            {
                "root": str(root),
                "stage": key,
                "artifact": "negate.py" if key == "implementation" else key + ".md",
                "summary": key,
            },
        )

    delegate = (
        "delegate_to_coder",
        {
            "goal": "Implement negate(a).",
            "target_files": ["negate.py"],
            "context_files": ["architecture.md"],
        },
    )
    checks = (
        "goal_project_check",
        {
            "commands": json.dumps(
                [
                    {
                        "kind": "lint",
                        "argv": ["python", "-m", "py_compile", "negate.py"],
                    },
                    {
                        "kind": "test",
                        "argv": [
                            "python",
                            "-c",
                            "from negate import negate; assert negate(0)==0",
                        ],
                    },
                ]
            )
        },
    )
    review = ("goal_project_review", {})

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as srv:
        base = f"http://127.0.0.1:{srv.server_port}/v1"
        assert (
            install.main(
                [
                    "--yes",
                    "--home",
                    str(home),
                    "--locale",
                    "en",
                    "--inference",
                    "lmstudio",
                    "--model",
                    "owner",
                    "--url",
                    base,
                    "--context",
                    "65536",
                    "--role",
                    "code",
                    "lmstudio",
                    "builder",
                    base,
                    "-",
                    "--modules",
                    "core,verify,goals,router,sandbox,models,memory",
                ]
            )
            == 0
        )
        root.mkdir(exist_ok=True, parents=True)
        (root / "brief.md").write_text("Negate integers.")
        (root / "architecture.md").write_text("Write negate(a) in negate.py.")
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            launch("plugins", "enable", "sandbox")
            if offline:
                calls.extend([stage("brief"), stage("architecture"), delegate])
                reply = launch(
                    "chat",
                    "--session",
                    "default",
                    stdin="Implement negate, use the coder.\ny\n/q\n",
                )
                assert not calls and any(t[0] == "builder" for t in requests)
                assert not (root / "negate.py").exists()
                assert "Verified negation." not in reply, reply[-450:]
                assert not reviews and state("blocked")
                return
            calls.extend(
                [
                    stage("brief"),
                    stage("architecture"),
                    delegate,
                    stage("implementation"),
                    checks,
                    ("goal_step_done", {"n": 1, "note": "Implemented"}),
                    review,
                ]
            )
            a = launch(
                "chat",
                "--session",
                "default",
                stdin="Implement negate, use the coder.\ny\ny\n/q\n",
            )
            assert not calls and len(reviews) == 1, (requests, a[-900:])
            assert (root / "negate.py").read_text() == first
            assert "Verified negation." not in a
            original_id = state("blocked")
            regression = json.loads(checks[1]["commands"])
            regression[1]["argv"][-1] += "; assert negate(4)==-4"
            checks = ("goal_project_check", {"commands": json.dumps(regression)})
            calls.extend(
                [
                    delegate,
                    stage("implementation"),
                    checks,
                    review,
                    ("goal_step_done", {"n": 2, "note": "Verified"}),
                ]
            )
            b = launch("chat", "--session", "default", stdin="Resume\ny\ny\n/q\n")
            assert not calls and len(reviews) == 2, (requests, b[-900:])
            assert (root / "negate.py").read_text() == fixed
            assert b.count("Verified negation.") == 1, b
            assert state("done") == original_id
            assert [model for model, *_ in requests].count("builder") == 2
            assert requests[-1][0] == "owner"
            assert len(list((home / "plans").glob("goal-*.md"))) == 1
            launch("digest", "--session", "default")
            launch("digest", "--session", "default")
            assert len(summaries) == 1
            with closing(sqlite3.connect(home / "ely.db")) as db:
                assert db.execute(
                    "SELECT session_id,scope,summary,outcome FROM episodes"
                ).fetchall() == [("default", "default", "Negation verified", "done")]
                assert db.execute(
                    "SELECT content FROM messages WHERE session_id='default' AND role='user' ORDER BY id"
                ).fetchall() == [("Implement negate, use the coder.",), ("Resume",)]
        finally:
            srv.shutdown()
            thread.join()
