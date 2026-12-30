"""The supervisor must attribute a failed launch to that process alone."""

import logging
import subprocess
import sys
from types import SimpleNamespace

import pytest

from plugins.models import plugin


@pytest.fixture
def supervisor(tmp_path, monkeypatch):
    service = plugin.ModelsPlugin()
    service.log = logging.getLogger("test.models")
    service.logfile = tmp_path / "llama-server.log"
    service.pidfile = tmp_path / "llama-server.pid"
    service.ready = lambda *_: pytest.fail("the test process already exited")
    spawn = subprocess.Popen

    def finished(*args, **kwargs):
        proc = spawn(*args, **kwargs)
        assert proc.wait(timeout=15) == 1
        return proc

    monkeypatch.setattr(plugin.subprocess, "Popen", finished)
    return service


def fail(service, data):
    code = f"import sys;sys.stderr.buffer.write({data!r});sys.exit(1)"
    message = service._launch("test", SimpleNamespace(alias="test"), [sys.executable, "-IBc", code])
    assert message.startswith("ОШИБКА")
    assert service.proc is None and not service.pidfile.exists()
    return message


@pytest.mark.parametrize("line", [b"", "Новый сбой".encode(), b"bad byte: \xff"])
def test_never_report_a_previous_launch(supervisor, line):
    first = fail(supervisor, b"earlier-private-record: Address already in use")
    assert "earlier-private-record" in first and "Порт занят" in first
    current = fail(supervisor, line)
    assert "earlier-private-record" not in current
    assert "Порт занят" not in current
    assert line.decode(errors="replace") in current
    assert supervisor.logfile.read_bytes().endswith(b"Address already in use" + line)


@pytest.mark.parametrize("mode", ["rotated", "missing", "large"])
def test_log_changes_do_not_break_failure_cleanup(supervisor, mode, monkeypatch):
    start = plugin.subprocess.Popen

    def change_log(*args, **kwargs):
        proc = start(*args, **kwargs)
        path = supervisor.logfile
        if mode == "large":
            with path.open("ab") as out:
                out.write(b"x" * 200_000 + b" most recent failure")
        else:
            path.rename(path.with_suffix(".previous"))
            if mode == "rotated":
                path.write_bytes(b"private log from a different process")
        return proc

    monkeypatch.setattr(plugin.subprocess, "Popen", change_log)
    current = fail(supervisor, b"early failure")
    assert "private log" not in current
    assert len(current) < 17_000
    if mode == "large":
        assert current.endswith("most recent failure")


def test_failed_pid_publication_leaves_no_unmanaged_server(tmp_path, monkeypatch):
    service = plugin.ModelsPlugin()
    service.log = logging.getLogger("test.models")
    service.logfile = tmp_path / "server.log"
    service.pidfile = tmp_path / "unwritable"
    service.pidfile.mkdir()
    service.proc = None
    service.ready = lambda *_: pytest.fail("cannot advertise untracked process")
    cmd = [sys.executable, "-IBc", "import time;time.sleep(60)"]
    real_spawn = subprocess.Popen
    children = []

    def record(*args, **kwargs):
        children.append(real_spawn(*args, **kwargs))
        return children[-1]

    monkeypatch.setattr(plugin.subprocess, "Popen", record)
    try:
        result = service._launch("test", SimpleNamespace(alias="test"), cmd)
        assert result.startswith("ОШИБКА") and "PID" in result
        assert service.pidfile.is_dir()
        assert service.proc is None
        assert all(child.poll() is not None for child in children)
    finally:
        for child in children:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=10)


def local_service(tmp_path, *, running=""):
    service = plugin.ModelsPlugin()
    profiles = {
        name: SimpleNamespace(alias=name.upper(), ctx=8192)
        for name in ("coder", "general", "gemma4gm")
    }
    cfg = SimpleNamespace(
        model=SimpleNamespace(base_url="http://127.0.0.1:8000/v1", name="TEST"),
        profiles=profiles,
        paths=SimpleNamespace(home=tmp_path),
        router={"chat_profile": "general", "coder_profile": "coder"},
    )
    client = SimpleNamespace(use_profile=lambda p: setattr(client, "selected", p))
    service.alive = lambda: bool(running)
    service.ready = lambda alias: alias == running
    service.setup(SimpleNamespace(cfg=cfg, log=logging.getLogger("test.models"), llm=client))
    assert service.local_controls()
    return service


@pytest.mark.parametrize("marker", [b"\xff", b"retired", b"coder", b"directory"])
def test_bad_marker_never_breaks_startup_or_requests_a_dead_profile(tmp_path, marker):
    path = tmp_path / "current-model"
    if marker == b"directory":
        path.mkdir()
    else:
        path.write_bytes(marker)
    service = local_service(tmp_path)
    assert service.expected_profile() == ""
    assert service.default_profile() == "general"
    assert service.client.selected is None
    if marker != b"directory":
        assert path.read_bytes() == marker


@pytest.mark.parametrize("running", ["", "GEMMA4GM", "OTHER"])
def test_legacy_marker_uses_the_known_alias_without_adopting_another_model(tmp_path, running):
    path = tmp_path / "current-model"
    path.write_text("gemma4", encoding="utf-8")
    service = local_service(tmp_path, running=running)
    assert service.default_profile() == "gemma4gm"
    assert service.current == ("gemma4gm" if running == "GEMMA4GM" else "")
    assert service.expected_profile() == ("" if running == "OTHER" else "gemma4gm")
    assert service.client.selected is service.profiles.get(service.current)
    assert path.read_text(encoding="utf-8") == "gemma4"


def test_exit_during_readiness_cannot_publish_a_dead_model(tmp_path):
    service = local_service(tmp_path)
    events = []
    service.ctx.bus = SimpleNamespace(emit=lambda name, **_: events.append(name))

    def ready(alias):
        service.proc.terminate()
        service.proc.wait(timeout=10)
        return True

    service.ready = ready
    cmd = [sys.executable, "-IBc", "import time;time.sleep(60)"]
    try:
        result = service._launch("general", service.profiles["general"], cmd)
        assert result.startswith("ОШИБКА")
        assert not service.current and service.client.selected is None
        assert "model.up" not in events
        assert not service.statefile.exists() and not service.pidfile.exists()
    finally:
        if service.proc is not None and service.proc.poll() is None:
            service.proc.kill()
            service.proc.wait(timeout=10)


@pytest.mark.parametrize("change", ["other", "directory"])
def test_crash_does_not_clear_a_replacement_pid_marker(tmp_path, change):
    service = local_service(tmp_path)
    service.pidfile = tmp_path / "llama-server.pid"

    def ready(alias):
        service.proc.terminate()
        service.proc.wait(timeout=10)
        if change == "other":
            service.pidfile.write_text("999999", encoding="ascii")
        else:
            service.pidfile.unlink()
            service.pidfile.mkdir()
        return True

    service.ready = ready
    cmd = [sys.executable, "-IBc", "import time;time.sleep(60)"]
    try:
        failure = service._launch("general", service.profiles["general"], cmd)
        assert failure.startswith("ОШИБКА") and service.proc is None
        if change == "other":
            assert service.pidfile.read_text(encoding="ascii") == "999999"
        else:
            assert service.pidfile.is_dir()
    finally:
        if service.proc is not None and service.proc.poll() is None:
            service.proc.kill()
            service.proc.wait(timeout=10)
