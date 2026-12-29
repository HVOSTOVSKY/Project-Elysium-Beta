"""Exercise the CLI with an isolated configuration and no model server."""

import tomllib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from ely import cli


def test_config_init_must_not_replace_concurrent_writer(tmp_path, monkeypatch):
    path = tmp_path / "temp" / "ely.toml"
    args = SimpleNamespace(init=True, path=str(path))
    mkdir = Path.mkdir

    def competing_writer(folder, *args, **kwargs):
        mkdir(folder, *args, **kwargs)
        if folder == path.parent:
            path.write_text("# own", encoding="utf-8")

    monkeypatch.setattr(Path, "mkdir", competing_writer)
    assert cli.cmd_config(None, args) == 1
    assert path.read_text(encoding="utf-8") == "# own"


def test_config_init_is_exclusive_and_parseable(tmp_path):
    path = tmp_path / "sub" / "ely.toml"
    args = SimpleNamespace(init=True, path=str(path))
    assert cli.cmd_config(None, args) == 0
    assert tomllib.loads(path.read_text(encoding="utf-8"))
    assert cli.cmd_config(None, args) == 1


@pytest.mark.parametrize(
    "command,expected",
    [
        (["users"], 0),
        (["plugins"], 0),
        (["skills"], 1),
        (["images"], 1),
        (["models", "list"], 1),
        (["schedule", "list"], 1),
        (["resume"], 0),
    ],
)
def test_offline_routes_close_app(tmp_path, monkeypatch, command, expected):
    app = Mock()
    app.cfg.paths.home = tmp_path
    app.registry.services = {}
    app.registry.plugins = {}
    app.store.users.return_value = []
    app.registry.status_table.return_value = []
    monkeypatch.setattr(cli.Config, "load", lambda: app.cfg)
    monkeypatch.setattr(cli, "setup_logging", Mock())
    monkeypatch.setattr(cli, "App", lambda cfg: app)
    assert cli.main(command) == expected
    app.close.assert_called_once_with()


def test_unavailable_model_profile_and_unknown_task():
    registry = Mock()
    plugin = Mock()
    registry.services = {"models": plugin, "scheduler": plugin}
    app = SimpleNamespace(registry=registry)
    assert cli.cmd_models(app, SimpleNamespace(action="start", profile="")) == 1
    plugin.model_start.assert_not_called()
    plugin.run_task.return_value = "нет задачи"
    assert cli.cmd_schedule(app, SimpleNamespace(action="run", task_id="none")) == 1
    plugin.run_task.assert_called_once_with("none")


@pytest.mark.parametrize(
    "value,expected", [("", False), (" да ", True), ("Y", True), ("no", False)]
)
def test_explicit_approval(monkeypatch, value, expected):
    monkeypatch.setattr("builtins.input", lambda prompt: value)
    assert cli.cli_approve("test", "test") is expected


def test_direct_digest_without_memory():
    app = SimpleNamespace(registry=SimpleNamespace(plugins={}))
    assert cli.cmd_digest(app, SimpleNamespace()) == 1


def test_unknown_direct_model_action_never_stops_service():
    models = Mock()
    assert cli.cmd_models(None, SimpleNamespace(action="invalid"), models) == 1
    models.model_stop.assert_not_called()


def test_digest_skips_persona_refresh_after_deferral(tmp_path, monkeypatch):
    app = Mock()
    app.cfg.paths.home = tmp_path
    memory = Mock()
    memory.memory_digest.return_value = "отложено: модель не ответила"
    memory.refresh_personas.return_value = []
    app.registry.plugins = {"memory": SimpleNamespace(instance=memory)}
    monkeypatch.setattr(cli.Config, "load", lambda: app.cfg)
    monkeypatch.setattr(cli, "setup_logging", Mock())
    monkeypatch.setattr(cli, "App", lambda cfg: app)
    assert cli.main(["digest", "--session", "trial", "--limit", "2", "--persona"]) == 1
    memory.memory_digest.assert_called_once_with(session_id="trial", limit=2)
    memory.refresh_personas.assert_not_called()
    app.close.assert_called_once()
