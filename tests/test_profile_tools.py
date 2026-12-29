"""Public profile tools run only against the selected test data."""

import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path


def test_move_preview_and_explicit_scope(tmp_path):
    root = Path(__file__).resolve().parents[1]
    profile = tmp_path / "new profile"
    profile.mkdir()
    config = profile / "ely.toml"
    config.write_text(
        '[telegram]\nenabled=true\nadmin_chats=["42"]\nallowed_chats=["42"]\n'
    )
    target = profile / "ely.db"

    def run(*flags):
        return subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                str(root / "tools/merge_owner_memory.py"),
                *flags,
            ],
            env=dict(os.environ, ELY_HOME=str(profile)),
            cwd=tmp_path,
            timeout=10,
            capture_output=True,
            text=True,
        )

    with closing(sqlite3.connect(target)) as db:
        db.execute("CREATE TABLE facts(scope TEXT, fact TEXT, UNIQUE(scope,fact))")
        db.executemany(
            "INSERT INTO facts VALUES(?,?)",
            [
                ("web:local", "a"),
                ("web:local", "b"),
                ("telegram:42", "a"),
                ("tg:17", "z"),
            ],
        )
        db.commit()

        def rows():
            return set(db.execute("SELECT scope,fact FROM facts"))

        initial = rows()
        assert run("--current").returncode != 0 and rows() == initial
        with config.open("a") as stream:
            stream.write('owner_work_chat="42"\n')
        preview = run("--current", "--dry-run")
        assert preview.returncode == 0, preview.stderr
        assert rows() == initial
        assert run("--current").returncode == run("--current").returncode == 0
        assert rows() == initial - {("web:local", "b")} | {("telegram:42", "b")}


def test_owner_notification_endpoint_is_local_explicit_and_validates_before_send(
    tmp_path, monkeypatch
):
    import json
    from http.client import HTTPConnection
    from threading import Thread
    from unittest.mock import Mock

    from test_workstation_port import prepare

    from ely.app import App
    from ely.conversation import Conversations
    from ely.web import server

    cfg = prepare(tmp_path, monkeypatch, "telegram")
    cfg.telegram.enabled = True
    cfg.telegram.admin_chats = ["72", "73"]
    root = tmp_path / "exports"
    root.mkdir()
    export = root / "mix.ogg"
    export.write_bytes(b"audio")
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        tg = app.registry.channels["telegram"]
        tg.bot = Mock()
        tg.bot.send.return_value = {"message_id": 50}
        with server(chat, 0) as http:
            runner = Thread(target=http.serve_forever)
            runner.start()

            def post(session, files):
                with closing(
                    HTTPConnection("127.0.0.1", http.server_port, timeout=4)
                ) as conn:
                    conn.request(
                        "POST",
                        "/api/notify",
                        json.dumps({"text": "Ready", "files": files}),
                        {"Content-Type": "application/json", "X-Session": session},
                    )
                    res = conn.getresponse()
                    return res.status, json.loads(res.read())

            try:
                key = http.entry.split("#")[1]
                assert post("invalid", [str(export)])[0] == 403
                assert post(key, [str(export)])[0] == 403
                tg.notifications = True
                assert post(key, [str(export)])[0] == 403
                tg.attachments = True
                assert post(key, [str(export), str(tmp_path / "ely.toml")])[0] == 403
                tg.bot.send_file.assert_not_called()
                tg.bot.send.assert_not_called()
                assert post(key, [str(export)]) == (200, {"reply": {"ok": True}})
                assert tg.bot.send_file.call_count == 1
                assert str(tg.bot.send_file.call_args.args[0]) == "72"
                assert tg.bot.send_file.call_args.args[1] == export
                from tools import codex_say

                monkeypatch.setenv("ELY_PANEL_SESSION", key)
                monkeypatch.setenv("ELY_PANEL_PORT", str(http.server_port))
                assert codex_say.say("Test message") == {"ok": True}
                assert tg.bot.send.call_count == 1
            finally:
                http.shutdown()
                runner.join()
