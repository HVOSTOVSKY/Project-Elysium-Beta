"""Test the mesh worker lifecycle with local processes and no model downloads."""

import os
import sys
import threading
import time

import pytest

from modules.studio.mesh3d.studio import Studio

REQUEST = {"action": "generate", "engine": "trellis", "prompt": "a ceramic lamp"}


def test_failed_start_restores_previous_result_and_allows_retry(tmp_path, monkeypatch):
    studio = Studio(tmp_path)
    studio.state.update(phase="done", result="previous.glb")
    before = studio.state.copy()

    def fail(thread):
        raise RuntimeError("threads exhausted")

    with monkeypatch.context() as patch:
        patch.setattr(threading.Thread, "start", fail)
        with pytest.raises(RuntimeError, match="threads exhausted"):
            studio.handle(REQUEST)
    assert studio.state == before
    assert studio.handle(REQUEST)["busy"]
    studio.close()
    assert not studio.handle({"action": "state"})["busy"]


def test_closed_studio_cannot_launch_again(tmp_path):
    studio = Studio(tmp_path)
    studio.close()
    studio.close()
    with pytest.raises(ValueError, match="closed"):
        studio.handle(REQUEST)


def test_cancel_during_setup_skips_launch(tmp_path, monkeypatch):
    studio = Studio(tmp_path)
    launched = []

    def prepare(job):
        studio.stop.set()
        return ["unused"]

    monkeypatch.setattr(studio, "command", prepare)
    monkeypatch.setattr(studio, "execute", lambda *args: launched.append(args))
    studio.run(dict(REQUEST), "test")
    assert studio.state["phase"] == "cancelled"
    assert not launched


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups")
def test_cancel_stops_nested_worker(tmp_path, monkeypatch):
    studio = Studio(tmp_path)
    child = (
        "from pathlib import Path; import time; Path('ready').touch(); "
        "time.sleep(1); Path('leaked').touch()"
    )
    worker = (
        "import subprocess, sys, time; "
        f"subprocess.Popen([sys.executable, '-c', {child!r}]); time.sleep(10)"
    )
    monkeypatch.setattr(studio, "command", lambda job: [sys.executable, "-c", worker])
    task = studio.handle(REQUEST)
    folder = studio.root / "jobs" / task["id"]
    try:
        deadline = time.monotonic() + 5
        while not (folder / "ready").exists():
            assert time.monotonic() < deadline, studio.state
            time.sleep(0.01)
        studio.handle({"action": "cancel", "id": task["id"]})
    finally:
        studio.close()
    assert studio.state["phase"] == "cancelled"
    time.sleep(1.15)
    assert not (folder / "leaked").exists()


def test_expanded_paths_and_runnable_interpreter(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    studio = Studio(tmp_path, {"trellis": "~/text", "pixal3d": "~/image"})
    assert studio.engine == tmp_path / "image"
    assert studio.trellis == tmp_path / "text"
    if os.name == "posix":
        for engine in (studio.engine, studio.trellis):
            path = engine / "runtime/bin/python"
            path.parent.mkdir(parents=True)
            path.touch(mode=0o600)
            with pytest.raises(ValueError, match="executable"):
                studio.command(
                    {
                        "engine": "trellis" if engine == studio.trellis else "pixal3d",
                        "resolution": 512,
                    }
                )


@pytest.mark.parametrize("engine", ["pixal3d", "trellis"])
def test_relative_runtime_survives_job_directory(tmp_path, monkeypatch, engine):
    from pathlib import Path

    monkeypatch.chdir(tmp_path)
    root = tmp_path / ("Движок 3D " + engine)
    python = root / "runtime/bin/python"
    python.parent.mkdir(parents=True)
    python.touch(mode=0o700)
    studio = Studio(tmp_path, {engine: root.name})
    original = Path.is_file

    def installed(path):
        return original(path) or (path.absolute().is_relative_to(root) and path.name != "python")

    monkeypatch.setattr(Path, "is_file", installed)
    assert studio._available(engine)
    command = studio.command({"engine": engine, "resolution": 512})
    job = tmp_path / "mesh3d/jobs/1234"
    job.mkdir(parents=True)
    monkeypatch.chdir(job)
    assert original(Path(command[0]))
    assert Path(command[0]) == python
    assert Path(command[-1]) == root
