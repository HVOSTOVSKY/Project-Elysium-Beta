"""Exercise ComfyUI interpreter selection before resource acquisition and subprocess launch."""

import importlib.util
import logging
import os
import sys
import venv
from pathlib import Path
from types import SimpleNamespace

import pytest

from modules.studio.imagegen import worker
from modules.studio.imagegen.engine import Request
from modules.studio.imagegen.plugin import ImagegenPlugin

EXE = "Scripts/python.exe" if os.name == "nt" else "bin/python"


@pytest.fixture
def root(tmp_path, monkeypatch):
    directory = tmp_path / "Комната 東京"
    directory.mkdir()
    (directory / "main.py").touch()
    monkeypatch.setattr(importlib.util, "find_spec", lambda _: object())
    return directory


@pytest.mark.parametrize("locale", ["ru", "en", "ja", "zh"])
@pytest.mark.parametrize("problem", ["offline", "loop", "partial"])
def test_broken_environment_never_borrows_or_starts_parent(root, monkeypatch, locale, problem):
    env = root / ".venv"
    if problem == "partial":
        env.mkdir()
    else:
        try:
            env.symlink_to(".venv" if problem == "loop" else "offline/env", target_is_directory=True)
        except OSError as exc:
            pytest.skip(str(exc))
    studio = object.__new__(ImagegenPlugin)
    studio.log = logging.getLogger("test.imagine")
    studio.ctx = SimpleNamespace(cfg=SimpleNamespace(locale=locale, comfyui={"workdir": str(root)}))
    studio.registry = SimpleNamespace(entries=[SimpleNamespace(gaps=[])])
    studio.dir = root / "imagegen"
    ready, message = studio.health()
    assert not ready and str(root) in message and ".venv/" + EXE in message
    assert "[comfyui]" in message and "[imagegen]" in message
    monkeypatch.setattr(studio, "_models_service", lambda: pytest.fail("unexpected loan"))
    frames = [{"prompt": "hills"}]
    assert studio.draw_frames("test", frames) == frames
    monkeypatch.setattr(worker.subprocess, "run", lambda *a, **kw: pytest.fail("wrong interpreter"))
    with pytest.raises(FileNotFoundError, match=r"\.venv"):
        worker.run_worker(Request("hills"), str(root), [], "out", "")


def test_standalone_requires_importable_libraries(root, monkeypatch):
    assert not worker.runtime_problem(str(root), "en")
    assert worker.venv_python(str(root)) == sys.executable
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None if name == "torch" else object())
    assert worker.runtime_problem(str(root), "en")

    def unavailable(name):
        raise ValueError("missing module spec")

    monkeypatch.setattr(importlib.util, "find_spec", unavailable)
    assert worker.runtime_problem(str(root), "en")


def test_inaccessible_environment_does_not_mask_second_choice(root, monkeypatch):
    exe = root / ".venv" / EXE
    exe.parent.mkdir(parents=True)
    exe.touch(mode=0o755)
    stat = Path.stat

    def selective_stat(path, *args, **kwargs):
        if root / "venv" in path.parents:
            raise PermissionError(str(path))
        return stat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", selective_stat)
    assert worker.venv_python(str(root)) == str(exe)
    assert not worker.runtime_problem(str(root), "en")


@pytest.mark.skipif(os.name == "nt", reason="POSIX venv layout")
def test_python3_only_venv_runs_real_worker_and_preserves_prefix(root, monkeypatch):
    env = root / "venv"
    venv.EnvBuilder(with_pip=False, symlinks=False).create(env)
    (env / "bin/python").unlink()
    assert not worker.runtime_problem(str(root), "ru")
    assert worker.venv_python(str(root)) == str(env / "bin/python3")
    monkeypatch.setattr(worker, "WORKER_CODE", """
import json, sys
from pathlib import Path
Path(sys.argv[2]).write_text(json.dumps(dict(ok=True, prefix=sys.prefix)), encoding="utf-8")
""")
    result = worker.run_worker(Request("hills"), str(root), [], "out", "")
    assert result == {"ok": True, "prefix": str(env)}
    preferred = root / ".venv/bin/python"
    preferred.parent.mkdir(parents=True)
    preferred.symlink_to(sys.executable)
    assert worker.venv_python(str(root)) == str(preferred)


def test_unreadable_env_directory_is_not_a_standalone_install(root, monkeypatch):
    lstat = Path.lstat

    def inaccessible(path, *args, **kwargs):
        if path == root / "venv":
            raise PermissionError(str(path))
        return lstat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "lstat", inaccessible)
    assert "venv/" + EXE in worker.runtime_problem(str(root), "en")
    with pytest.raises(FileNotFoundError, match="venv"):
        worker.venv_python(str(root))


@pytest.mark.parametrize("case", ["foreign-home", "foreign-path", "standalone"])
def test_worker_python_environment(root, monkeypatch, case):
    parent = root / "launcher"
    venv.EnvBuilder(with_pip=False).create(parent)
    target = parent if case == "standalone" else root / ".venv"
    if target != parent:
        venv.EnvBuilder(with_pip=False).create(target)
    else:
        monkeypatch.setattr(sys, "executable", str(parent / EXE))
    monkeypatch.setenv("VIRTUAL_ENV", str(parent))
    monkeypatch.setenv("PATH", str((parent / EXE).parent) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("PYTHONPATH", str(parent / "foreign"))
    if case == "foreign-home":
        monkeypatch.setenv("PYTHONHOME", str(parent / "missing"))
    else:
        monkeypatch.delenv("PYTHONHOME", raising=False)
    before = dict(os.environ)
    monkeypatch.setattr(worker, "WORKER_CODE", """
import json, os, shutil, sys
from pathlib import Path
result = dict(ok=True, prefix=sys.prefix, active=os.getenv("VIRTUAL_ENV"),
              path=shutil.which("python"), pythonpath=os.getenv("PYTHONPATH"))
Path(sys.argv[2]).write_text(json.dumps(result), encoding="utf-8")
""")
    result = worker.run_worker(Request("hills"), str(root), [], "out", "", cpu=True)
    assert result["ok"], result
    assert Path(result["prefix"]) == target
    assert result["active"] == str(target)
    assert Path(result["path"]) == target / EXE
    assert result["pythonpath"] is None
    assert dict(os.environ) == before
