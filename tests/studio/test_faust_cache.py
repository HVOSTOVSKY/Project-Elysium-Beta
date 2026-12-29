"""Check the host boundary without a compiler or audio device."""

import sys
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest

from modules.studio.music.faust import Instruments
from modules.studio.music.vst import VstRack


def test_recover_after_partial_render(tmp_path, monkeypatch):
    rack = VstRack(tmp_path)
    rack.python = Path(sys.executable)
    instrument = Instruments(tmp_path, rack)
    monkeypatch.setattr(instrument, "find", lambda _: "tone")
    monkeypatch.setattr(instrument, "meta", lambda _: {"params": [], "tables": False})
    monkeypatch.setattr(instrument, "_key", lambda _: "revision")
    monkeypatch.setattr(instrument, "source", lambda _: tmp_path / "tone.dsp")
    destinations = []

    def host(task):
        path = Path(task["out"])
        destinations.append(path)
        if len(destinations) == 1:
            path.write_bytes(b"RIFF")
            return
        with wave.open(str(path), "wb") as wav:
            wav.setparams((2, 2, 44100, 0, "NONE", ""))
            wav.writeframes(b"\x01\x00" * 32)

    monkeypatch.setattr(rack, "call", host)
    track = SimpleNamespace(ely={"id": "tone"}, sorted=lambda: [])

    def render():
        return instrument.render(None, track, float)

    with pytest.raises(ValueError, match="WAV"):
        render()
    assert not list(rack.cache.iterdir())
    out = render()
    good = out.read_bytes()
    assert render() == out and len(destinations) == 2
    out.write_bytes(good[:-2])
    assert render().read_bytes() == good
    assert len(destinations) == 3 and out not in destinations
