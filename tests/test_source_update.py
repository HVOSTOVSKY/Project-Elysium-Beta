"""Source distribution upgrades and isolated batch runs."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_isolated_chunk(tmp_path):
    folder = tmp_path / "repo"
    tests = folder / "tests"
    tests.mkdir(parents=True)
    (folder / "scripts").mkdir()
    script = folder / "scripts/run_chunk.py"
    if (ROOT / "scripts/run_chunk.py").exists():
        shutil.copy2(ROOT / "scripts/run_chunk.py", script)
    (tests / "test_a.py").write_text("""import os
from pathlib import Path
def check():
    Path(os.environ["ELY_HOME"],"old").touch()
if __name__=="__main__":
    check()
""")
    (tests / "test_b.py").write_text("""import os
from pathlib import Path
def test_live_assertion():
    profile=Path(os.environ["ELY_HOME"])
    assert not (profile/"old").exists()
    Path("ran").write_text(str(profile))
    assert False
""")
    result = subprocess.run(
        [sys.executable, str(script), "0", "2"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 1 and "test_b" in result.stdout
    assert not Path((tmp_path / "ran").read_text()).exists()


def test_original_tree_installs_from_another_directory(tmp_path):
    root = tmp_path / "checkout"
    home = tmp_path / "old profile $ and space"
    old = home / "app/ely"
    old.mkdir(parents=True)
    (old / "mark").write_text("previous")
    (home / "ely.toml").write_text("existing")
    for folder in (
        "ely",
        "plugins/skills",
        "tests",
        "tools",
        "scripts",
        "desktop/app/src",
        "desktop/app/ui",
        "desktop/app/assets",
        "desktop/tools",
        "gamesmith",
        "bundled_skills",
        "evals/coding",
    ):
        (root / folder).mkdir(parents=True, exist_ok=True)
    for name in (
        "install.sh",
        "tools/install_code.py",
        "tools/stamp_build.py",
        "pyproject.toml",
    ):
        if (ROOT / name).exists():
            shutil.copy2(ROOT / name, root / name)
    (root / "desktop/app/assets/icon-256.png").touch()
    (root / "scripts/run_chunk.py").touch()
    (root / "ely/__init__.py").touch()
    (root / "ely/cli.py").write_text("import os\nprint(os.environ['ELY_HOME'])")
    (root / "tests/test_phase1.py").write_text("assert True")
    run = subprocess.run(
        ["sh", str(root / "install.sh"), str(home)],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        timeout=20,
    )
    assert run.returncode == 0, run.stderr
    assert (home / "ely.toml").read_text() == "existing"
    assert (home / "app/BUILD.json").is_file()
    assert next((home / "backups/app").glob("*/ely/mark")).read_text() == "previous"
    env = dict(os.environ)
    env.pop("ELY_HOME", None)
    assert subprocess.check_output(
        [str(home / "bin/ely")], cwd=tmp_path, text=True, env=env
    ).strip() == str(home)


def test_repository_update_rejects_unresolved_revision(tmp_path):
    home = tmp_path / "profile"
    home.mkdir()
    (home / "run.py").write_text("previous")
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "tools/deploy.py"),
            "--home",
            str(home),
            "--ref",
            "does-not-exist",
        ],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        timeout=20,
    )
    assert result.returncode and "revision" in result.stderr
    assert (home / "run.py").read_text() == "previous"
    assert len(list(home.iterdir())) == 1
