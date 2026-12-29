"""Exercise the terminal entry points in an isolated standard profile."""

import json
import os
import subprocess
import sys
from contextlib import closing
from types import SimpleNamespace

import pytest

import install
from ely.app import App
from ely.cli import main


@pytest.fixture
def profile(tmp_path, monkeypatch):
    from distribution.components import NODES, PY

    engine = tmp_path / "ComfyUI"
    for name in ("main.py", f"venv/{PY}", *NODES):
        item = engine / name
        item.parent.mkdir(exist_ok=True, parents=True)
        item.write_text("fixture")
        item.chmod(0o755)
    (engine / "models").mkdir()
    home = tmp_path / "Eliza 家"
    monkeypatch.setenv("ELY_HOME", str(home))
    args = ["--yes", "--home", str(home), "--locale", "ru", "--model", "fixture",
            "--add", "imagegen", "--search-root", str(tmp_path)]
    assert install.main(args) == 0
    return home


def test_installed_profile_commands(profile, tmp_path):
    def run(*args, status=0):
        result = subprocess.run(
            [sys.executable, "-I", "-B", str(profile / "run.py"), *args],
            cwd=tmp_path, capture_output=True, encoding="utf8", timeout=60,
            env=dict(os.environ, ELY_HOME=str(tmp_path / "other")),
        )
        assert result.returncode == status, result.stderr
        return result.stdout

    listing = run("skills")
    assert "gm-system-dev" in listing and "project-workflow" in listing
    assert "gm-system-dev" in run("skills", "check", "gm-system-dev")
    path = profile / "skills/core/gm-system-dev/SKILL.md"
    original = path.read_bytes()
    path.write_bytes(original + b"\nmanual revision\n")
    run("skills", "check", "missing-skill", status=1)
    assert path.read_bytes() != original
    run("skills", "sync")
    assert path.read_bytes() == original
    assert any(b"manual revision" in p.read_bytes() for p in
               (profile / "skills/.history/gm-system-dev").glob("*.md"))
    assert "новых сообщений" in run("digest", "--limit", "1")
    assert "реестр пуст" in run("images", "show")
    assert "задач нет" in run("schedule")
    assert "fixture" in run("models", "list")
    run("models", "start", "missing", status=1)
    assert not (tmp_path / "other").exists()


def test_schedule_command_reports_real_status(profile, monkeypatch, capsys):
    from ely.core.llm import LLM

    with closing(App()) as app:
        service = app.registry.services["scheduler"]
        service.schedule_add("solo", "0 10 * * *", "Test the offline path")
        service.schedule_add("locked", "0 10 * * *", "not-allowed", kind="shell")
    monkeypatch.setattr(LLM, "health", lambda *a: (False, "offline"))
    assert main(["schedule", "run", "solo"]) == 1
    assert main(["schedule", "run", "locked"]) == 1
    with closing(App()) as app:
        service = app.registry.services["scheduler"]
        assert "отложено" in service.tasks["solo"].last_status
        assert "ОТМЕНЕНО" in service.tasks["locked"].last_status
    closed = []
    agent = SimpleNamespace(ask=lambda _: SimpleNamespace(text="Done", stopped=""),
                            close=lambda: closed.append(True))
    monkeypatch.setattr(LLM, "health", lambda *a: (True, "ok"))
    monkeypatch.setattr(App, "agent", lambda *a, **kw: agent)
    assert main(["schedule", "run", "solo"]) == 0
    assert closed == [True]
    tasks = json.loads((profile / "schedule.json").read_bytes())
    solo = next(task for task in tasks if task["id"] == "solo")
    assert solo["runs"] == 2 and solo["last_status"] == "ок"
    assert main(["schedule", "remove", "solo"]) == 0
    assert main(["schedule", "run", "solo"]) == 1
    capsys.readouterr()
    assert main(["schedule", "list"]) == 0
    result = capsys.readouterr().out
    assert "locked" in result and "solo" not in result


def test_scheduler_closes_failed_agent_and_can_retry(profile, monkeypatch):
    with closing(App()) as app:
        service = app.registry.services["scheduler"]
        service.app = app
        service.schedule_add("mix", "0 12 * * *", "demo")
        monkeypatch.setattr(app.llm, "health", lambda: (True, "ok"))
        closed = []

        def fail(_):
            assert service.is_running("mix")
            assert not service.run_once("mix")[0]
            assert service.tasks["mix"].last_status != "ок"
            raise RuntimeError("fixture failure")

        agent = SimpleNamespace(ask=fail, close=lambda: closed.append(True))
        monkeypatch.setattr(app, "agent", lambda **kw: agent)
        assert not service.run_once("mix")[0]
        assert "fixture failure" in service.tasks["mix"].last_status
        assert not service.is_running("mix")
        agent.ask = lambda _: SimpleNamespace(text="", stopped="cancelled")
        assert not service.run_once("mix")[0]
        assert "cancelled" in service.tasks["mix"].last_status
        assert closed == [True, True]


def test_local_model_commands_propagate_errors_without_live_server():
    from ely.cli import cmd_models

    models = SimpleNamespace(model_stop=lambda: "unconfirmed",
                             swap_to=lambda key: (key == "test", key, 0.1))
    assert cmd_models(None, SimpleNamespace(action="stop"), models) == 1
    assert cmd_models(None, SimpleNamespace(action="start", profile="test"), models) == 0
    models.model_stop = lambda: "llama-server остановлен"
    assert cmd_models(None, SimpleNamespace(action="stop"), models) == 0
