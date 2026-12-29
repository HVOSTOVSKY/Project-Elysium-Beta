"""The standard panel must start in a Python-only installation."""

import subprocess
import sys
from pathlib import Path

import pytest
from test_workstation_port import prepare

ROOT = Path(__file__).resolve().parents[1]


def test_panel_starts_without_site_packages(tmp_path, monkeypatch):
    prepare(tmp_path, monkeypatch, "local_web")
    check = """
import sys
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
sys.path[:0] = [sys.argv[1], sys.argv[2]]
from ely.app import App
from ely.kernel.config import Config
cfg = Config.load(Path(sys.argv[2]) / "ely.toml")
with closing(App(cfg)) as app:
    panel = app.registry.channels["local_web"]
    room = panel._room
    with patch("subprocess.Popen") as capture:
        room.want()
        if room.thread:
            room.thread.join(5)
            assert not room.thread.is_alive()
        assert room.snapshot()["music"] is False
        room.want()
        capture.assert_not_called()
    assert panel.chat_job("current")["state"] == "none"
    assert "numpy" not in sys.modules
"""
    proc = subprocess.run(
        [sys.executable, "-I", "-S", "-B", "-c", check, str(ROOT / "src"), str(tmp_path)],
        capture_output=True, text=True, timeout=30,
    )
    assert proc.returncode == 0, proc.stderr


@pytest.mark.parametrize("tempo", [60, 90, 120, 140, 160])
def test_room_detects_a_steady_beat_when_available(tempo):
    np = pytest.importorskip("numpy")
    from modules.communications.local_web.room import RATE, analyze, onset_envelope

    t = np.arange(RATE * 6) / RATE
    beat = np.sin(2 * np.pi * 220 * t) * np.exp(-30 * (t % (60 / tempo)))
    beat += 0.03 * np.sin(2 * np.pi * 330 * t)
    rms, flux = onset_envelope(beat)
    measured = analyze(rms, flux)
    assert measured["music"] and abs(measured["bpm"] - tempo) < 5
    assert not analyze(*onset_envelope(np.zeros(RATE * 6)))["music"]
