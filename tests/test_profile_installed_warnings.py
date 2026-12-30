"""Source hints on installed files must follow an explicitly selected profile."""

from types import SimpleNamespace

import pytest

from ely.kernel.config import Config
from modules.development.fs.plugin import FilesPlugin


def checkout(folder):
    target = folder / "plugins" / "demo.py"
    target.parent.mkdir(parents=True)
    for filename in ("install.sh", "pyproject.toml"):
        (folder / filename).touch()
    target.touch()
    return target


@pytest.mark.parametrize("action", ["write", "patch", "indent"])
@pytest.mark.parametrize("available", [False, True])
def test_warnings_follow_the_active_workspace(tmp_path, monkeypatch, action, available):
    other = tmp_path / "other"
    monkeypatch.setenv("ELY_HOME", str(other))
    config = tmp_path / "ely.toml"
    config.write_text('[paths]\nhome="Профиль"\nworkdir="Код 事業"\n', encoding="utf-8")
    cfg = Config.load(config)
    wrong = checkout(other / "workspace")
    monkeypatch.chdir(other / "workspace")
    old = checkout(cfg.paths.home / "workspace")
    if available:
        right = checkout(cfg.paths.workdir)
    files = FilesPlugin()
    files.setup(SimpleNamespace(cfg=cfg))
    path = cfg.paths.home / "app/plugins/demo.py"
    if action == "write":
        report = files.write_file(str(path), "run()")
    else:
        path.parent.mkdir(parents=True)
        path.write_text("    run()\n    stop()\n", encoding="utf-8")
        prior = "run()" if action == "patch" else "run()\nstop()"
        report = files.patch(str(path), prior, "updated()")
        assert "updated()" in path.read_text(encoding="utf-8")
    assert "install.sh" in report
    assert str(old) not in report and str(wrong) not in report
    if available:
        assert str(right) in report
        assert right.read_bytes() == b""
    assert "install.sh" not in files.write_file(str(cfg.paths.workdir / "source.py"), "run()")
