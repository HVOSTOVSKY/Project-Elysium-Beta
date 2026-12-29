"""Check the owner migration with isolated processes and the installed plugins."""

import inspect
import os
import socket
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch


def test_installed_panel_after_owner_migration(tmp_path):
    root = Path(__file__).resolve().parents[1]
    profile = tmp_path / "Профиль 広場"
    env = dict(
        os.environ,
        ELY_HOME=str(profile),
        HOME=str(tmp_path),
        PYTHONUTF8="1",
        ELY_TELEGRAM_TOKEN="fixture",
    )

    def run(script, *args):
        subprocess.run(
            [sys.executable, "-E", "-s", "-B", str(script), *args],
            cwd=tmp_path,
            env=env,
            timeout=90,
            check=True,
        )

    run(
        root / "install.py",
        "--modules",
        "standard",
        "--channels",
        "telegram,miniapp",
        "--origin",
        "https://example.invalid",
        "--telegram-users",
        "72,73",
        "--telegram-owner",
        "72",
        "--home",
        str(profile),
        "--yes",
        "--model",
        "offline",
    )
    cfg = profile / "ely.toml"
    text = cfg.read_text(encoding="utf8")
    assert "owner_work_chat" not in text
    cfg.write_text(
        text.replace("[telegram]", '[telegram]\nowner_work_chat="72"'), encoding="utf8"
    )
    migrate = root / "tools/merge_owner_memory.py"
    run(__file__, "start")
    run(migrate, "--current", "--dry-run")
    run(__file__, "preview")
    run(migrate, "--current")
    run(__file__, "migrated")
    run(__file__, "reopened")


def check_panel(step):
    home = Path(os.environ["ELY_HOME"]).resolve()
    sys.path[:0] = [str(home / name) for name in ("lib", "deps", ".")]
    from ely.app import App
    from ely.channels import Transport
    from ely.conversation import Conversations
    from ely.kernel.config import Config

    with (
        closing(App(Config.load(home / "ely.toml"))) as app,
        closing(Conversations(app)) as chat,
    ):
        send = Mock(side_effect=AssertionError("unexpected send"))
        transport = Transport(chat, "telegram", {"users": [72, 73]}, "fixture", send)
        transport.rich.work_queue = transport.inbox
        transport.inbox.background = True
        panel = app.registry.channels["local_web"]
        will = app.registry.services["will"]
        for cls in (App, Transport, type(panel), type(will), type(transport.rich)):
            assert Path(inspect.getfile(cls)).resolve().is_relative_to(home)
        store = app.store
        if step == "start":
            for sid, topic in (
                ("web-local", "old sketchbook"),
                ("other", "standalone note"),
            ):
                store.open_session(sid, scope="web:local")
                store.log(sid, "user", topic)
        (scope,) = store.db.execute(
            "SELECT scope FROM sessions WHERE id='web-local'"
        ).fetchone()
        if step in ("start", "preview"):
            assert scope == "web:local"
            assert "old sketchbook" in will.topics()
            return
        assert scope == "telegram:72"
        if step == "migrated":
            assert "old sketchbook" not in will.topics()
            assert panel.set_unified(True)["unified"]
        assert transport.inbox.panel_link("72")
        topics = will.topics()
        assert "old sketchbook" in topics and "standalone note" not in topics
        if step == "reopened":
            panel.set_unified(False)
            assert "old sketchbook" not in will.topics()
        send.assert_not_called()


if __name__ == "__main__":
    with patch.object(socket.socket, "connect", side_effect=OSError("offline")):
        check_panel(sys.argv[1])
