"""Profile updates replace installed code without touching the user's state."""

import subprocess
import sys
from pathlib import Path

import pytest

import install as installer


@pytest.fixture
def profile(tmp_path):
    home = tmp_path / "Элиза $ home 家"
    assert (
        installer.main(
            [
                "--home",
                str(home),
                "--yes",
                "--modules",
                "will",
                "--channels",
                "web",
                "--model",
                "local",
            ]
        )
        == 0
    )
    (home / "lib/ely/previous.py").write_text("build = 1")
    (home / "plugins/will/previous.py").write_text("build = 1")
    (home / "plugins/custom").mkdir()
    (home / "plugins/custom/extra").write_text("keep")
    (home / ".env").write_text("TEST=keep")
    return home


def update(home, *args):
    return subprocess.run(
        [
            sys.executable,
            str(Path(installer.__file__)),
            "--yes",
            "--home",
            str(home),
            *args,
        ],
        cwd=home.parent,
        text=True,
        capture_output=True,
        timeout=30,
    )


def test_upgrade_and_revert(profile):
    files = {
        p: p.read_bytes()
        for p in (
            profile / "ely.toml",
            profile / ".env",
            profile / "plugins/custom/extra",
            profile / "ely.db",
        )
    }
    result = update(profile, "--update", "--dry-run")
    assert result.returncode == 0, result.stderr
    assert not (profile / "backups").exists()
    assert (profile / "lib/ely/previous.py").is_file()
    result = update(profile, "--update")
    assert result.returncode == 0, result.stderr
    for path in ("lib/ely/previous.py", "plugins/will/previous.py"):
        assert not (profile / path).exists()
    assert not (profile / "plugins/gm").exists()
    assert all(p.read_bytes() == v for p, v in files.items())
    assert subprocess.check_output(
        [sys.executable, "-I", str(profile / "run.py"), "roles"], cwd=profile.parent
    )
    (profile / ".env").write_text("TEST=updated")
    result = update(profile, "--rollback")
    assert result.returncode == 0, result.stderr
    assert (profile / ".env").read_text() == "TEST=updated"
    for path in ("lib/ely/previous.py", "plugins/will/previous.py"):
        assert (profile / path).read_text() == "build = 1"


def test_interrupted_update_blocks_launch_until_recovered(profile):
    script = """
import install, os, sys
from pathlib import Path
home=Path(sys.argv[1])
move=Path.rename
def crash(path, target):
    result=move(path,target)
    if path==home/"plugins/will":
        os._exit(77)
    return result
Path.rename=crash
install.main(["--home",str(home),"--yes","--update"])
"""
    run = subprocess.run(
        [sys.executable, "-c", script, str(profile)],
        cwd=Path(installer.__file__).parent,
        timeout=30,
    )
    assert run.returncode == 77
    assert not (profile / "plugins/will").exists()
    damaged = subprocess.run(
        [sys.executable, "-I", str(profile / "run.py"), "roles"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert damaged.returncode and "--recover" in damaged.stderr
    assert update(profile, "--update").returncode
    assert update(profile, "--recover").returncode == 0
    assert (profile / "plugins/will/previous.py").is_file()
    assert (profile / "lib/ely/previous.py").is_file()
    assert not (profile / "backups/updates/pending").exists()


def test_activation_error_restores_all_paths(profile, monkeypatch):
    rename = Path.rename

    def fail(path, target):
        if target == profile / "plugins/will" and "new" in path.parts:
            raise PermissionError("busy module")
        return rename(path, target)

    monkeypatch.setattr(Path, "rename", fail)
    assert installer.main(["--home", str(profile), "--update", "--yes"]) == 2
    assert (profile / "lib/ely/previous.py").is_file()
    assert (profile / "plugins/will/previous.py").is_file()
    assert not (profile / "backups/updates/pending").exists()


def test_build_receipt_matches_active_version(profile):
    import json

    from ely import __version__, news

    receipt = profile / "lib/ely/BUILD.json"
    data = json.loads(receipt.read_text(encoding="utf8")) if receipt.exists() else {}
    assert data.get("installed") and "commit" in data
    assert news.latest() == __version__
    assert news.for_reader(True) != news.for_reader(False)
    receipt.write_text('{"commit":"older"}')
    assert update(profile, "--update").returncode == 0
    assert json.loads(receipt.read_bytes())["commit"] != "older"
    assert update(profile, "--rollback").returncode == 0
    assert json.loads(receipt.read_bytes())["commit"] == "older"


def test_studio_session_prevents_update(profile):
    from ely.core.heavy import heavy_job

    with heavy_job(profile, "render"):
        result = update(profile, "--update")
    assert result.returncode != 0
    assert (profile / "lib/ely/previous.py").exists()


def test_updates_reject_changed_selection(profile):
    assert update(profile, "--update", "--modules", "core").returncode != 0
    assert (profile / "plugins/will/previous.py").exists()


def test_rollback_restores_workstation_with_core(profile):
    import os

    from ely.workstation import executable_name

    binary = os.environ.get("ELYSIUM_TEST_DAW_BINARY")
    if not binary or not Path(binary).is_file():
        pytest.skip("Requires a supplied workstation release")
    target = profile / "bin" / executable_name()
    target.write_bytes(b"previous executable")
    target.chmod(0o755)
    invalid = profile.parent / "invalid"
    invalid.write_bytes(b"not a native image")
    assert (
        update(profile, "--update", "--workstation-binary", str(invalid)).returncode
        != 0
    )
    assert target.read_bytes() == b"previous executable"
    result = update(profile, "--update", "--workstation-binary", binary)
    assert result.returncode == 0, result.stderr
    assert target.stat().st_size == Path(binary).stat().st_size
    assert os.access(target, os.X_OK)
    assert update(profile, "--rollback").returncode == 0
    assert target.read_bytes() == b"previous executable"
    assert (profile / "lib/ely/previous.py").is_file()
