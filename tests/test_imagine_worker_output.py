"""Keep diagnostic streams separate from the UTF-8 Imagine result file."""

import json
import os
import sys
from pathlib import Path

import pytest

from modules.studio.imagegen import worker
from modules.studio.imagegen.engine import Request


def run(tmp_path, monkeypatch, logs):
    monkeypatch.setattr(worker, "venv_python", lambda _: sys.executable)
    folder = str(tmp_path)
    return worker._run_once(
        Request("Море 海", seed=715), folder, folder, folder, folder, logs.append, False
    )


@pytest.mark.parametrize("stream", ["ascii", "stdout", "stderr"])
def test_console_encoding_does_not_lose_the_frame(tmp_path, monkeypatch, stream):
    image = pytest.importorskip("PIL.Image")
    libs = str(Path(image.__file__).resolve().parents[1])
    folder = tmp_path / "Studio 青"
    folder.mkdir()
    png = folder / "корабль.png"
    image.new("RGB", (9, 7), "navy").save(png)
    (folder / "engine.py").write_text(
        f"""
import os
import sys
from types import SimpleNamespace as Request
sys.path.insert(0, {libs!r})
sys.modules['torch'] = None

class Engine:
    def __init__(self, log, **kwargs):
        self.log = log

    def generate(self, request):
        if {stream!r} != "ascii":
            os.write(1 if {stream!r} == "stdout" else 2, bytes([255, 254, 10]))
        self.log(request.prompt)
        return Request(reason="готово", seconds=1, trace=[], path={str(png)!r})
""",
        encoding="utf-8",
    )
    monkeypatch.setattr(worker, "__file__", str(folder / "worker.py"))
    encoding = "ascii:strict" if stream == "ascii" else "utf-8"
    monkeypatch.setenv("PYTHONIOENCODING", encoding)
    logs = []
    result = run(tmp_path, monkeypatch, logs)
    assert result["ok"] and result["path"] == str(png), result
    assert "Море 海" in logs and os.environ["PYTHONIOENCODING"] == encoding
    with image.open(png) as saved:
        assert json.loads(saved.info["elysium"])["request"]["prompt"] == "Море 海"
        saved.load()


@pytest.mark.parametrize(
    "raw",
    [
        b'{"ok": false, "reason": "\xe2',
        b"[" * 3000,
        b'{"ok": "False"}',
        b'{"ok": true, "seconds": "later"}',
        b'{"ok": true, "trace": 2}',
        b'{"ok": true, "peak_vram": NaN}',
        b'{"ok": true, "path": []}',
    ],
)
def test_broken_result_is_a_failure_even_when_the_worker_exited_normally(
    tmp_path, monkeypatch, raw
):
    monkeypatch.setattr(
        worker,
        "WORKER_CODE",
        f"""
import sys
from pathlib import Path
Path(sys.argv[2]).write_bytes({raw!r})
""",
    )
    result = run(tmp_path, monkeypatch, [])
    assert result["ok"] is False and result["reason"] and not result.get("path")


def test_diagnostics_still_explain_a_missing_reply(tmp_path, monkeypatch):
    monkeypatch.setattr(
        worker,
        "WORKER_CODE",
        """
import os
os.write(2, b'backend failed: ' + bytes([255]) + b' after setup')
raise SystemExit(7)
""",
    )
    result = run(tmp_path, monkeypatch, [])
    assert not result["ok"] and "7" in result["reason"]
    assert "backend failed" in result["reason"] and "after setup" in result["reason"]
