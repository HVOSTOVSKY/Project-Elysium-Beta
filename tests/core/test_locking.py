"""Check daemon restarts and diagnostics for an occupied profile."""

from types import SimpleNamespace

import pytest

from ely.cli import cmd_serve
from ely.core.file_lock import acquire
from ely.core.heavy import Busy, heavy_job, holder, lock_path


def test_second_server_preserves_pid(tmp_path, capsys):
    path = tmp_path / "serve.lock"
    app = SimpleNamespace(cfg=SimpleNamespace(paths=SimpleNamespace(home=tmp_path)))
    with path.open("w") as owner:
        acquire(owner)
        owner.write("1234")
        owner.flush()
        assert cmd_serve(app, None) == 1
        assert path.read_text() == "1234"
        assert "1234" in capsys.readouterr().out


@pytest.mark.parametrize("raw", [b"[]", b'{"since":null}', b'{"since":"NaN"}', b"\xff"])
def test_busy_even_with_invalid_metadata(tmp_path, raw):
    with heavy_job(tmp_path, "task"):
        lock_path(tmp_path).write_bytes(raw)
        assert holder(tmp_path)
        with pytest.raises(Busy), heavy_job(tmp_path, "other"):
            pytest.fail("second job entered")
    assert holder(tmp_path) == ""


def test_lock_between_processes(tmp_path):
    import subprocess
    import sys
    from pathlib import Path

    code = """
from ely.core.heavy import heavy_job, holder, Busy
import sys
assert "first" in holder(sys.argv[1])
try:
    with heavy_job(sys.argv[1], "second"):
        raise AssertionError("overlap")
except Busy:
    pass
"""
    with heavy_job(tmp_path, "first"):
        subprocess.run([sys.executable, "-B", "-c", code, str(tmp_path)],
                       check=True, timeout=15, cwd=Path(__file__).parents[2] / "src")
    with heavy_job(tmp_path, "third"):
        assert "third" in holder(tmp_path)
