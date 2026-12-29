"""Desktop renderer discovery and Linux shortcut maintenance."""

import os

import pytest

from modules.studio.music import native
from tools import deploy


def test_alternate_cargo_directory(tmp_path, monkeypatch):
    target = tmp_path / "My builds"
    binary = (
        target
        / "release"
        / ("elysium-desktop.exe" if os.name == "nt" else "elysium-desktop")
    )
    binary.parent.mkdir(parents=True)
    binary.write_bytes(b"fixture")
    binary.chmod(0o755)
    monkeypatch.setenv("CARGO_TARGET_DIR", str(target))
    monkeypatch.delenv("ELYSIUM_DESKTOP_RENDERER", raising=False)
    monkeypatch.delenv("ELY_STUDIO", raising=False)
    monkeypatch.setattr(native, "installed", lambda home: None)
    monkeypatch.setattr(native.shutil, "which", lambda cmd: None)
    assert native.executable() == binary
    monkeypatch.setenv("ELYSIUM_DESKTOP_RENDERER", str(tmp_path / "explicit"))
    assert native.executable() == tmp_path / "explicit"


@pytest.mark.skipif(os.name == "nt", reason="Freedesktop launcher")
def test_desktop_update_preserves_actions_and_backup(tmp_path):
    program = tmp_path / "source"
    program.write_bytes(b"application")
    lib = tmp_path / "programs and 50%"
    entry = tmp_path / "app.desktop"
    original = "[Desktop Entry]\nExec=previous\nName=App\n[Desktop Action Tools]\nExec=unrelated\n"
    entry.write_text(original)
    installed = deploy.install_desktop_binary(
        "badcafe", source=program, lib=lib, desktop_file=entry, _build=False
    )
    assert installed.read_bytes() == b"application"
    assert os.access(installed, os.X_OK)
    assert 'Exec="' + str(installed).replace("%", "%%") + '"' in entry.read_text()
    assert entry.read_text().endswith("Exec=unrelated\n")
    assert (tmp_path / "app.desktop.before-badcafe").read_text() == original


def test_gamesmith_commands_from_checkout_and_profile(tmp_path, monkeypatch):
    import hashlib
    import subprocess
    from pathlib import Path

    import install
    from ely.install import install as unpack
    from modules.integrations.desktop import gamesmith
    from tools.package_modules import package

    monkeypatch.delenv("ELY_GAMESMITH_ROOT", raising=False)
    root = Path(install.__file__).parent
    profile = tmp_path / "Game profile"
    profile.mkdir()
    install.prepare_code(profile)
    binary = package("gamesmith", tmp_path / "archives")
    unpack(binary, hashlib.sha256(binary.read_bytes()).hexdigest(), profile)
    for directory in (root, profile):
        if directory == profile:
            monkeypatch.setattr(gamesmith, "APP_ROOT", profile)
        cmd, cwd = gamesmith.command("library", "--help")
        assert cwd == directory
        result = subprocess.run(
            cmd, cwd=cwd, capture_output=True, text=True, timeout=15
        )
        assert result.returncode == 0, result.stderr
        assert "--query" in result.stdout
