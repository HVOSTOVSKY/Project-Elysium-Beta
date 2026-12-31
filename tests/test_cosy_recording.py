"""CosyVoice must leave existing recordings intact until a new take is ready."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from plugins.tts import cosyvoice


@pytest.fixture
def studio(tmp_path):
    home = tmp_path / "Тест · 音"
    for name in ("python", "cosyvoice/cli/cosyvoice.py", "cosyvoice3.yaml", "ref.wav"):
        path = home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(mode=0o700)
    calls = []

    def ask(payload, timeout):
        calls.append(payload["op"])
        Path(payload["out"]).write_bytes(b"fresh")
        return {"seconds": 1.0}

    options = {
        "cosy_python": str(home / "python"),
        "cosy_root": str(home),
        "cosy_model": str(home),
        "cosy_sample": str(home / "ref.wav"),
        "cosy_prompt": "hello",
    }
    models = SimpleNamespace(
        current="chat",
        release_vram=lambda: calls.append("release"),
        model_start=lambda name: calls.append("restore " + name),
    )
    engine = cosyvoice.CosyVoiceEngine(
        home,
        SimpleNamespace(info=lambda *args: None),
        models=models,
        worker=SimpleNamespace(ask=ask, stop=lambda: calls.append("stop")),
        options=options,
    )
    engine._worker_device = "gpu"
    assert engine.available()
    return engine, calls


@pytest.mark.parametrize("op", ["speak", "revoice"])
@pytest.mark.parametrize(
    "failure", ["worker", "partial", "timeout", "empty", "missing"]
)
def test_failed_recording_preserves_neighbor_and_previous_output(
    studio, monkeypatch, op, failure
):
    engine, calls = studio
    folder = engine.home / "takes"
    folder.mkdir()
    dest = folder / "音.ogg"
    nearby = folder / "音.worker.wav"
    dest.write_bytes(b"old")
    nearby.write_bytes(b"independent")
    before = set(folder.iterdir())

    def encode(argv, **kwargs):
        if failure != "missing":
            Path(argv[-1]).write_bytes(b"" if failure == "empty" else b"partial")
        if failure == "timeout":
            raise cosyvoice.subprocess.TimeoutExpired(argv, 120)
        return SimpleNamespace(returncode=int(failure == "partial"), stderr="disk full")

    def fail(payload, timeout):
        Path(payload["out"]).write_bytes(b"interrupted")
        raise cosyvoice.CosyVoiceError("interrupted")

    if failure == "worker":
        monkeypatch.setattr(engine._worker, "ask", fail)
    monkeypatch.setattr(cosyvoice.subprocess, "run", encode)
    with pytest.raises((cosyvoice.CosyVoiceError, cosyvoice.subprocess.TimeoutExpired)):
        if op == "speak":
            engine.speak("hello", dest)
        else:
            engine.revoice(engine.reference, dest)
    assert dest.read_bytes() == b"old"
    assert nearby.read_bytes() == b"independent"
    assert set(folder.iterdir()) == before
    assert calls[0] == "release" and calls[-2:] == ["stop", "restore chat"]


@pytest.mark.parametrize("op", ["speak", "revoice"])
def test_wav_commit_only_replaces_requested_path(studio, op):
    engine, calls = studio
    dest = engine.home / "line.wav"
    nearby = engine.home / "line.worker.wav"
    nearby.write_bytes(b"recording")
    dest.write_bytes(b"previous take")
    if op == "speak":
        assert engine.speak("hello", dest, nearby, "transcript") == dest
    else:
        assert engine.revoice(nearby, dest) == dest
    assert dest.read_bytes() == b"fresh"
    assert nearby.read_bytes() == b"recording"
    assert calls == ["release", op, "stop", "restore chat"]


@pytest.mark.parametrize(
    "invalid", ["source", "sample", "voice", "prompt", "text", "long"]
)
def test_bad_input_never_releases_the_chat_model(studio, invalid):
    engine, calls = studio
    missing = engine.home / "missing.wav"
    dest = engine.home / "unused.wav"
    with pytest.raises((ValueError, cosyvoice.CosyVoiceError)):
        if invalid == "source":
            engine.revoice(missing, dest)
        elif invalid == "sample":
            engine.revoice(engine.reference, dest, sample=missing)
        elif invalid == "voice":
            engine.speak("hello", dest, sample=missing, prompt_text="transcript")
        elif invalid == "prompt":
            engine.speak("hello", dest, sample=engine.reference, prompt_text="  ")
        else:
            engine.speak(" " if invalid == "text" else "x" * 20_001, dest)
    assert calls == []
    assert not dest.exists()


@pytest.mark.parametrize("empty", [False, True])
def test_no_wav_from_worker_cannot_reuse_a_neighbor(studio, monkeypatch, empty):
    engine, calls = studio
    dest = engine.home / "another.wav"
    nearby = engine.home / "another.worker.wav"
    dest.write_bytes(b"prior")
    nearby.write_bytes(b"unrelated")

    def no_audio(payload, timeout):
        if empty:
            Path(payload["out"]).touch()
        return {}

    monkeypatch.setattr(engine._worker, "ask", no_audio)
    with pytest.raises(cosyvoice.CosyVoiceError):
        engine.speak("hello", dest)
    assert dest.read_bytes() == b"prior"
    assert nearby.read_bytes() == b"unrelated"
    assert calls[-2:] == ["stop", "restore chat"]
