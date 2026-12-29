"""A shared installation supplies code only when the operator selects it."""

from contextlib import closing

import pytest
from test_workstation_port import prepare

from ely.app import App
from ely.kernel.config import Config


def test_selected_catalog_keeps_data_and_exclusions_local(tmp_path, monkeypatch):
    installed = tmp_path / "installed"
    installed.mkdir()
    prepare(installed, monkeypatch, "skills daily")
    modules = installed / "plugins"
    monkeypatch.setenv("ELY_PLUGIN_DIR", str(modules))
    for name in ("one", "two"):
        root = tmp_path / name
        root.mkdir()
        config = root / "ely.toml"
        config.write_text('[plugins]\ndisabled=["daily"]\n', encoding="utf-8")
        cfg = Config.load(config)
        with closing(App(cfg)) as app:
            assert "skill_load" in app.registry.tools
            assert not app.registry.plugins["daily"].instance
            assert app.cfg.paths.db == root / "ely.db"
            skill = app.registry.plugins["skills"].instance.find("testing")
            assert skill.path.is_relative_to(root)
            assert "local edit" not in skill.path.read_text(encoding="utf-8")
            skill.path.write_text("local edit", encoding="utf-8")
    assert not (installed / "ely.db").exists()


def test_explicit_or_existing_profile_takes_precedence(tmp_path, monkeypatch):
    monkeypatch.setenv("ELY_PLUGIN_DIR", str(tmp_path / "missing"))
    path = tmp_path / "ely.toml"
    path.write_text("[plugins]\ndirs=[]\n", encoding="utf-8")
    assert Config.load(path).plugins.dirs == []
    path.unlink()
    (tmp_path / "plugins").mkdir()
    assert Config.load(path).plugins.dirs == [str(tmp_path / "plugins")]


@pytest.mark.parametrize("path", ["relative", "missing"])
def test_invalid_catalog_is_not_silently_ignored(tmp_path, monkeypatch, path):
    value = path if path == "relative" else str(tmp_path / path)
    monkeypatch.setenv("ELY_PLUGIN_DIR", value)
    with pytest.raises(ValueError, match="ELY_PLUGIN_DIR"):
        Config.load(tmp_path / "ely.toml")
