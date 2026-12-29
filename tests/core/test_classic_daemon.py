"""Run the installed daemon with a separate app tree and an existing profile."""

import signal
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from ely import run
from ely.cli import cmd_serve
from ely.kernel import Config, config


@pytest.fixture
def layout(tmp_path, monkeypatch):
    monkeypatch.setenv("ELY_HOME", str(tmp_path))
    monkeypatch.setenv("ELY_LEGACY_PROFILE", "1")
    package = tmp_path / "app"
    code = package / "ely/kernel/config.py"
    code.parent.mkdir(parents=True)
    code.touch()
    monkeypatch.setattr(config, "__file__", str(code))
    (package / "plugins").mkdir()
    (tmp_path / "plugins").mkdir()
    profile = tmp_path / "ely.toml"
    profile.write_text('locale="ru"\n')
    return profile


def test_old_install_finds_bundled_and_local_plugins(layout, monkeypatch):
    home = layout.parent
    dirs = [str(home / "app/plugins"), str(home / "plugins")]
    assert Config.load(layout).plugins.dirs == dirs
    monkeypatch.delenv("ELY_LEGACY_PROFILE")
    assert Config.load(layout).plugins.dirs == dirs[1:]


def test_unrelated_code_does_not_trust_the_profile_app_directory(layout, monkeypatch):
    monkeypatch.setattr(config, "__file__", str(layout.parent / "external/ely/kernel/config.py"))
    assert Config.load(layout).plugins.dirs == [str(layout.parent / "plugins")]


def test_redirected_bundle_is_rejected(layout):
    folder = layout.parent / "app/plugins"
    folder.rename(folder.with_name("other"))
    folder.symlink_to("other", target_is_directory=True)
    with pytest.raises(ValueError):
        Config.load(layout)


def test_classic_serve_uses_existing_services_once(layout, monkeypatch):
    cfg = Config.load(layout)
    prior = signal.getsignal(signal.SIGTERM)
    start = Mock(side_effect=lambda: (signal.raise_signal(signal.SIGTERM), ["webui"])[1])
    app = SimpleNamespace(cfg=cfg, start_background=start)
    monkeypatch.setattr(run, "launch", Mock(return_value=2))
    assert cmd_serve(app, SimpleNamespace()) == 0
    start.assert_called_once_with()
    run.launch.assert_not_called()
    assert signal.getsignal(signal.SIGTERM) == prior


@pytest.mark.parametrize("section", ["clients", "services"])
def test_explicit_channel_settings_use_standard_launcher(layout, monkeypatch, section):
    layout.write_text(f'[{section}]\nenabled=[]\n')
    cfg = Config.load(layout)
    monkeypatch.setattr(run, "launch", Mock(return_value=2))
    assert cmd_serve(SimpleNamespace(cfg=cfg), SimpleNamespace()) == 2
    run.launch.assert_called_once()


def test_classic_daemon_refuses_another_polling_client(layout):
    from ely.core.file_lock import acquire

    cfg = Config.load(layout)
    app = SimpleNamespace(cfg=cfg, start_background=Mock(return_value=[]))
    with (layout.parent / "clients.lock").open("a") as owner:
        acquire(owner)
        with pytest.raises(BlockingIOError):
            cmd_serve(app, SimpleNamespace())
    app.start_background.assert_not_called()
    assert cmd_serve(app, SimpleNamespace()) == 1
    app.start_background.assert_called_once_with()


def test_explicit_plugin_directories_are_respected(layout):
    layout.write_text('[plugins]\ndirs=[]\n')
    assert Config.load(layout).plugins.dirs == []
