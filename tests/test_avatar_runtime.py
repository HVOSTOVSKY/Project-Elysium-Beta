"""Optional Linux desktop checks using the installed studio avatar or an explicit override."""

import os
import selectors
import subprocess
import sys
import time
from pathlib import Path

import pytest


@pytest.fixture
def runtime(tmp_path):
    binary = os.environ.get("ELYSIUM_TEST_DAW_BINARY")
    model = os.environ.get("ELYSIUM_AVATAR_MODEL")
    if sys.platform != "linux" or not binary:
        pytest.skip("Set ELYSIUM_TEST_DAW_BINARY on Linux")
    env = dict(os.environ, HOME=str(tmp_path), ELY_HOME=str(tmp_path / "profile"),
               XDG_CONFIG_HOME=str(tmp_path / "config"), XDG_DATA_HOME=str(tmp_path / "data"),
               XDG_CACHE_HOME=str(tmp_path / "cache"), LIBGL_ALWAYS_SOFTWARE="1",
               ELY_RENDERER="software")
    profile = Path(env["ELY_HOME"])
    profile.mkdir()
    if model:
        env["ELYSIUM_AVATAR_MODEL"] = str(Path(model).resolve(strict=True))
    else:
        from distribution.identity import prepare

        prepare(profile, "en")
        env.pop("ELYSIUM_AVATAR_MODEL", None)
    env.pop("EGL_PLATFORM", None)
    return str(Path(binary).resolve(strict=True)), env


def test_linux_headless_worker_can_pause_and_resume(runtime):
    binary, env = runtime
    for name in ("DISPLAY", "WAYLAND_DISPLAY", "WAYLAND_SOCKET"):
        env.pop(name, None)
    size = 300 * 360 * 4
    with subprocess.Popen([binary, "--avatar-worker", "300", "360"], env=env,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as worker, \
            selectors.DefaultSelector() as selector:
        selector.register(worker.stdout, selectors.EVENT_READ)

        def frame():
            pixels = bytearray()
            end = time.monotonic() + 20
            while len(pixels) < size:
                assert selector.select(max(0, end - time.monotonic())), "Timed out reading RGBA"
                chunk = worker.stdout.read(size - len(pixels))
                assert chunk, "Worker exited before a complete frame"
                pixels.extend(chunk)
            assert any(pixels[3::4]), "All pixels transparent"

        try:
            worker.stdin.write(b"1|0|0|0|0||\n")
            frame()
            worker.stdin.write(b"0|0|0|0|0||\n")
            # Drain in-flight frames before requiring a full idle interval.
            end = time.monotonic() + 5
            while selector.select(0.8):
                assert time.monotonic() < end, "Worker still drawing while paused"
                frame()
            assert worker.poll() is None
            worker.stdin.write(b"1|0|0|0|0||\n")
            frame()
        finally:
            worker.stdin.close()
            try:
                worker.wait(timeout=3)
            except subprocess.TimeoutExpired:
                worker.kill()
                worker.wait()
        assert worker.returncode == 0


def _avatar_children(pid):
    for task in Path(f"/proc/{pid}/task").glob("*/children"):
        try:
            for child in task.read_text().split():
                args = (Path("/proc") / child / "cmdline").read_bytes().split(b"\0")
                if b"--avatar-worker" in args:
                    yield child
        except FileNotFoundError:
            continue


@pytest.mark.parametrize("page,quiet", [(3, False), (1, True), (0, False), (0, True)])
def test_worker_only_starts_on_home(runtime, tmp_path, page, quiet):
    if os.environ.get("ELYSIUM_TEST_VIRTUAL_DISPLAY") != "1":
        pytest.skip("Requires a dedicated virtual display and ELYSIUM_TEST_VIRTUAL_DISPLAY=1")
    binary, env = runtime
    image = tmp_path / "desktop.png"
    args = [binary, "--snapshot", str(image), "--snapshot-size", "1136x720",
            "--page", str(page), "--at", "4200"]
    if quiet:
        args.append("--calm")
    seen = set()
    with subprocess.Popen(args, env=env) as desktop:
        try:
            end = time.monotonic() + 30
            while desktop.poll() is None:
                assert time.monotonic() < end, "Desktop snapshot stalled"
                seen.update(_avatar_children(desktop.pid))
                time.sleep(0.02)
        finally:
            if desktop.poll() is None:
                desktop.kill()
    assert desktop.returncode == 0
    assert image.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    assert len(seen) == int(page == 0)
