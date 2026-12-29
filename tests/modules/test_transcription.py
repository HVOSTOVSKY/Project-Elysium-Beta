"""Offline segmentation, decoding, subprocess and profile checks."""

import logging
import shutil
import sys
import wave
from types import SimpleNamespace

import pytest

from ely.core.jsonworker import JsonWorker, WorkerError
from plugins.stt.split import cuts, regions
from plugins.stt.worker import IncompleteSpeech, hear


def test_quiet_regions_and_continuous_audio():
    assert not list(regions([0] * 1500))
    assert list(regions([100] * 80 + [0] * 350 + [100] * 80)) == [(0, 86), (424, 510)]
    assert list(regions([10] * 80 + [0] * 12 + [10] * 80)) == [(0, 172)]
    assert cuts([100] * 1100) == []
    assert cuts([100] * 850 + [0] * 10 + [100] * 580) == [855]
    for n in (1101, 1600, 2201, 9457):
        chunks = list(regions([100] * n))
        assert chunks[0][0] == 0 and chunks[-1][1] == n
        assert all(400 <= b - a <= 1100 for a, b in chunks)
        assert all(a[1] == b[0] for a, b in zip(chunks, chunks[1:], strict=False))
    with pytest.raises(ValueError):
        cuts([1], chunk_max=2)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="requires ffmpeg")
def test_recognize_across_gaps_and_reject_partial_audio(tmp_path):
    src = tmp_path / "audio.wav"
    parts = [i.to_bytes(2, "little") * 16000 for i in (5000, 3800, 2400)]
    with wave.open(str(src), "wb") as w:
        w.setparams((1, 2, 16000, 0, "NONE", ""))
        w.writeframes((bytes(32000 * 12)).join(parts))

    def transcribe(path):
        with wave.open(path) as f:
            assert f.getframerate() == 16000 and f.getnchannels() == 1
            data = f.readframes(f.getnframes())
            assert parts[len(seen)] in data
            seen.append(path)
        return SimpleNamespace(text=next(words))

    seen = []
    words = iter(["one", "два", "三"])
    assert (
        hear(SimpleNamespace(transcribe=transcribe), src, tmp_path, 30) == "one два 三"
    )
    assert len(seen) == 3
    assert list(tmp_path.iterdir()) == [src]
    words = iter(["first", "", "end"])
    seen.clear()
    with pytest.raises(IncompleteSpeech):
        hear(SimpleNamespace(transcribe=transcribe), src, tmp_path, 30)
    with pytest.raises(ValueError, match="duration"):
        hear(None, src, tmp_path, 3)


def test_worker_rejects_wrong_response_and_restarts():
    script = """import json,sys
print(json.dumps(dict(ready=True)),flush=True)
for row in sys.stdin:
    data=json.loads(row)
    print(json.dumps(dict(id=data["id"]+int(data["bad"]),text="ok")),flush=True)
"""
    worker = JsonWorker(
        lambda: [sys.executable, "-B", "-c", script],
        "test",
        load_sec=5,
        idle_sec=4,
        log=logging.getLogger(__name__),
    )
    try:
        with pytest.raises(WorkerError, match="mismatch"):
            worker.ask({"bad": True}, 5)
        assert not worker.alive()
        assert worker.ask({"bad": False}, 5)["text"] == "ok"
    finally:
        worker.stop()


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="requires ffmpeg")
def test_standalone_protocol_defaults_and_recovery(tmp_path):
    import json
    import subprocess
    from pathlib import Path

    from plugins.stt import worker

    with wave.open(str(tmp_path / "short.wav"), "wb") as output:
        output.setparams((1, 2, 16000, 0, "NONE", ""))
        output.writeframes(bytes(3200))
    harness = """
import runpy, sys
from types import SimpleNamespace
def load(model, **kwargs):
    assert model == "v3_e2e_rnnt" and kwargs["device"] == "cpu"
    return SimpleNamespace(eval=lambda: None)
sys.modules["torch"] = SimpleNamespace(set_num_threads=lambda n: print("threads", n))
sys.modules["gigaam"] = SimpleNamespace(load_model=load)
runpy.run_path(sys.argv.pop(), run_name="__main__")
"""
    run = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-c",
            harness,
            str(Path(worker.__file__).resolve()),
        ],
        cwd=tmp_path,
        timeout=15,
        capture_output=True,
        encoding="utf8",
        input='null\n{broken\n{"id":1,"path":null}\n{"id":2,"path":"absent.wav"}\n'
        '{"id":3,"path":"short.wav"}\n',
    )
    assert run.returncode == 0, run.stderr
    assert "threads 4" in run.stderr
    ready, kind, bad, missing, absent, valid = map(json.loads, run.stdout.splitlines())
    assert ready["ready"] and kind["error"] and bad["error"]
    assert missing["id"] == 1 and missing["error"]
    assert absent["id"] == 2 and absent["error"]
    assert valid["id"] == 3 and valid["text"] == "" and valid["sec"] >= 0


def _local_stt(home, model, **extra):
    from plugins.stt.plugin import Speech

    opts = dict(engine="gigaam", model=str(model), python=sys.executable, **extra)
    service = Speech()
    service.setup(SimpleNamespace(
        cfg=SimpleNamespace(locale="ru", raw_sections={"stt": opts}), home=home
    ))
    return service


def test_reuse_external_gigaam_weights(tmp_path):
    folder = tmp_path / "Модели речи"
    folder.mkdir()
    path = folder / "v3_e2e_rnnt.ckpt"
    path.write_bytes(b"weights")
    speech = _local_stt(tmp_path / "profile", path)
    assert not speech.weights()
    assert "токенизатор" in speech.missing()
    with pytest.raises(WorkerError, match="токенизатор"):
        speech.transcribe("absent.wav")
    assert not speech.worker.alive()
    token = folder / "v3_e2e_rnnt_tokenizer.model"
    token.touch()
    assert not speech.weights()
    token.write_bytes(b"tokenizer")
    assert speech.weights()
    args = speech.worker.argv()
    assert args[args.index("--model") + 1] == "v3_e2e_rnnt"
    assert args[args.index("--cache") + 1] == str(folder)
    assert "--offline" in args
    assert args[args.index("--scratch") + 1] == str(tmp_path / "profile" / "speech")
    path.unlink()
    assert not speech.weights()
    with pytest.raises(WorkerError, match="не скачаны"):
        speech.transcribe("absent.wav")


def test_explicit_finetune_and_cached_alias(tmp_path):
    custom = tmp_path / "studio copy.ckpt"
    custom.write_bytes(b"fine-tune")
    speech = _local_stt(tmp_path / "profile", custom, download=False)
    assert speech.weights()
    args = speech.worker.argv()
    assert args[args.index("--model") + 1] == str(custom)
    assert "--offline" in args
    with pytest.raises(ValueError):
        _local_stt(tmp_path, "../not-a-model")
    speech = _local_stt(tmp_path, "e2e_ctc", download=False)
    assert speech.recognizer == "v3_e2e_ctc"
    assert not speech.weights()


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="requires ffmpeg")
def test_retry_short_active_clip_only_when_empty(tmp_path):
    src = tmp_path / "brief.wav"
    pcm = b"\x00\x10" * 16000
    with wave.open(str(src), "wb") as file:
        file.setparams((1, 2, 16000, 0, "NONE", ""))
        file.writeframes(pcm)
    calls = []

    def transcribe(path):
        with wave.open(path) as clip:
            calls.append(clip.readframes(clip.getnframes()))
        return " " if len(calls) == 1 else "С возвращением"

    model = SimpleNamespace(transcribe=transcribe)
    assert hear(model, src, tmp_path, 1) == "С возвращением"
    assert calls == [pcm, pcm + bytes(25600)]
    assert hear(model, src, tmp_path, 1) == "С возвращением"
    assert len(calls) == 3
    with wave.open(str(src), "wb") as file:
        file.setparams((1, 2, 16000, 0, "NONE", ""))
        file.writeframes(bytes(len(pcm)))
    assert hear(model, src, tmp_path, 1) == ""
    assert len(calls) == 3


def test_gigaam_setup_reuses_local_interpreter_and_model(tmp_path, monkeypatch):
    import tomllib
    from pathlib import Path

    import install as installer

    saved = []
    monkeypatch.chdir(tmp_path)
    model = Path("Свой голос") / "v3_e2e_rnnt.ckpt"
    model.parent.mkdir()
    model.write_bytes(b"weights")
    model.with_name("v3_e2e_rnnt_tokenizer.model").write_bytes(b"tokenizer")
    python = Path("venv") / "python"
    python.parent.mkdir()
    python.touch()
    monkeypatch.setattr(installer, "probe", lambda *a: True)
    monkeypatch.setattr(installer, "provision", lambda a, _, deps, text:
                        saved.append((tomllib.loads(text)["stt"], deps)) or a.home / "run.py")
    args = ["--home", str(tmp_path / "profile"), "--yes", "--locale", "ru", "--channels",
            "web", "--model", "chat", "--modules", "stt", "--stt", "gigaam",
            "--stt-model", str(model), "--stt-python", str(python), "--fetch"]
    assert installer.main(args) == 0
    assert saved == [({"engine": "gigaam", "model": str(model.absolute()),
                       "python": str(python.absolute()), "download": False}, [])]
    model.unlink()
    assert installer.main(args) == 2
    assert len(saved) == 1


def test_gigaam_cache_reuse_requires_the_complete_selected_model(tmp_path, monkeypatch):
    from pathlib import Path

    from distribution.preflight import speech_config

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    folder = tmp_path / ".cache" / "gigaam"
    folder.mkdir(parents=True)
    args = SimpleNamespace(stt="gigaam", stt_model="", locale="ru")
    ckpt = folder / "v3_e2e_rnnt.ckpt"
    ckpt.write_bytes(b"weights")
    assert not speech_config(args)["model"]
    token = folder / "v3_e2e_rnnt_tokenizer.model"
    token.write_bytes(b"tokens")
    assert speech_config(args) == {"engine": "gigaam", "model": str(ckpt), "download": False}
    args.stt_model = "v2_rnnt"
    assert speech_config(args)["model"] == "v2_rnnt"
    args.stt_model = "e2e_rnnt"
    assert speech_config(args)["model"] == str(ckpt)
    token.unlink()
    args.stt_model = str(ckpt)
    with pytest.raises(ValueError, match="_tokenizer.model"):
        speech_config(args)
