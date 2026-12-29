"""Check termination on systems without POSIX process groups."""

import sys

from ely.core import process


def test_timeout_without_killpg(tmp_path, monkeypatch):
    monkeypatch.delattr(process.os, "killpg", raising=False)
    result = process.run([sys.executable, "-c", "import time; time.sleep(1)"], tmp_path, timeout=0)
    assert result["status"] == "timeout"
    assert result["exit_code"] is not None


def test_timeout(tmp_path):
    result = process.run([sys.executable, "-c", "import time; time.sleep(1)"], tmp_path, timeout=0)
    assert result["status"] == "timeout"
    assert result["exit_code"] is not None
