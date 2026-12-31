"""Check the actual avatar child when its parent closes during GPU work or a pipe write."""

import os
import selectors
import subprocess
import sys
import time
from pathlib import Path

import pytest


@pytest.mark.skipif(sys.platform != "linux", reason="Linux EGL worker")
@pytest.mark.parametrize("mode", ["drawing", "backpressure", "paused"])
def test_avatar_stops_on_input_eof(tmp_path, mode):
    binary = os.environ.get("ELYSIUM_TEST_DAW_BINARY")
    model = os.environ.get("ELYSIUM_AVATAR_MODEL")
    if not binary or not model:
        pytest.skip("Set ELYSIUM_TEST_DAW_BINARY and ELYSIUM_AVATAR_MODEL")
    env = dict(os.environ, HOME=str(tmp_path), ELY_HOME=str(tmp_path / "profile"),
               XDG_CACHE_HOME=str(tmp_path / "cache"), XDG_CONFIG_HOME=str(tmp_path / "config"),
               XDG_DATA_HOME=str(tmp_path / "data"), ELYSIUM_AVATAR_MODEL=str(Path(model).resolve(strict=True)))
    for _ in range(3 if mode == "drawing" else 1):
        with subprocess.Popen([binary, "--avatar-worker", "300", "360"], env=env,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as child:
            try:
                child.stdin.write(b"1|0|0|0|0||\n")
                with selectors.DefaultSelector() as events:
                    events.register(child.stdout, selectors.EVENT_READ)
                    end = time.monotonic() + 20
                    remaining = 300 * 360 * 4
                    while remaining:
                        assert events.select(max(0, end - time.monotonic())), "Missing frame"
                        data = child.stdout.read(remaining)
                        assert data
                        remaining -= len(data)
                    if mode == "backpressure":
                        # Leave the next frame in a full pipe even after stdin closes.
                        assert events.select(5)
                    elif mode == "paused":
                        child.stdin.write(b"0|0|0|0|0||\n")
                        time.sleep(0.15)
                    else:
                        time.sleep(0.032)
                child.stdin.close()
                assert child.wait(timeout=4) == 0
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()
