"""Whisper setup, local files and decoded recording limits."""

import shutil
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest

from distribution.preflight import speech_config
from plugins.stt.plugin import Speech


@pytest.mark.parametrize("engine", ["whisper.cpp", "faster-whisper"])
def test_local_whisper_model(tmp_path, monkeypatch, engine):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    folder = Path("音声 Models")
    folder.mkdir()
    for file in ("model.bin", "config.json", "tokenizer.json"):
        (folder / file).write_bytes(b"weights")
    model = folder / "model.bin" if engine == "whisper.cpp" else folder
    args = SimpleNamespace(stt=engine, stt_model=str(model))
    assert speech_config(args) == {
        "engine": engine,
        "model": str(model.resolve()),
        "download": False,
    }
    if engine == "faster-whisper":
        args.stt_model = "large-v3"
        assert speech_config(args) == {"engine": engine, "model": "large-v3"}
        args.stt_model = "org/custom-model"
        assert speech_config(args)["model"] == "org/custom-model"
        (folder / "tokenizer.json").unlink()
        args.stt_model = str(folder)
        with pytest.raises(ValueError, match="tokenizer"):
            speech_config(args)


def recognizer(tmp_path, engine, limit):
    model = tmp_path / "ggml.bin"
    model.write_bytes(b"weights")
    opts = {"engine": engine, "model": str(model), "max_sec": limit}
    cfg = SimpleNamespace(locale="zh", raw_sections={"stt": opts})
    speech = Speech()
    speech.setup(SimpleNamespace(home=tmp_path, cfg=cfg))
    return speech


@pytest.mark.parametrize("engine", ["whisper.cpp", "faster-whisper"])
def test_bound_before_recognition(tmp_path, monkeypatch, engine):
    with pytest.raises(ValueError, match="duration"):
        recognizer(tmp_path, engine, 0)
    speech = recognizer(tmp_path, engine, 1)
    src = tmp_path / "voice.wav"

    def unexpected(*a, **kw):
        pytest.fail("Overlong audio reached the model")

    speech.model = SimpleNamespace(transcribe=unexpected)
    monkeypatch.setattr("subprocess.run", unexpected)
    with wave.open(str(src), "wb") as f:
        f.setparams((1, 2, 16000, 0, "NONE", ""))
        f.writeframes(bytes(32002))
    with pytest.raises(ValueError, match="duration"):
        speech.transcribe(src)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="requires ffmpeg")
def test_telegram_opus_to_cli(tmp_path, monkeypatch):
    import subprocess

    speech = recognizer(tmp_path, "whisper.cpp", 1)
    run = subprocess.run
    src = tmp_path / "録音 1.ogg"

    def transcode(duration):
        run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=500:duration=" + duration,
                "-ac",
                "2",
                "-c:a",
                "libopus",
                str(src),
            ],
            check=True,
        )

    clips = []

    def cli(argv, **kwargs):
        if argv[0] != "whisper-cli":
            return run(argv, **kwargs)
        clip = Path(argv[argv.index("-f") + 1])
        clips.append(clip)
        assert clip != src and clip.parent.parent == speech.cache
        with wave.open(str(clip)) as wav:
            assert wav.getparams()[:3] == (1, 2, 16000)
            assert wav.getnframes() == 16000
        output = Path(argv[argv.index("-of") + 1])
        output.with_suffix(".txt").write_text(" 你好 ", encoding="utf8")
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(subprocess, "run", cli)
    transcode("1")
    assert speech.transcribe(src) == "你好"
    assert not clips[0].exists()
    transcode("1.5")
    with pytest.raises(ValueError, match="duration"):
        speech.transcribe(src)
    assert len(clips) == 1 and not list(speech.cache.iterdir())


def test_reuse_selected_snapshot_only(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    repo = tmp_path / "models--Systran--faster-whisper-large-v3"
    revision = "2" * 40
    folder = repo / "snapshots" / revision
    folder.mkdir(parents=True)
    (repo / "refs").mkdir()
    head = repo / "refs" / "main"
    head.write_text(revision)
    for file in ("model.bin", "config.json", "tokenizer.json"):
        (folder / file).write_bytes(b"weights")
    args = SimpleNamespace(stt="faster-whisper", stt_model="large-v3")
    assert speech_config(args) == {
        "engine": args.stt,
        "model": str(folder),
        "download": False,
    }
    args.stt_model = ""
    assert speech_config(args)["model"] == ""
    args.stt_model = "Systran/faster-whisper-large-v3"
    assert speech_config(args)["model"] == str(folder)
    head.write_text("../snapshots/" + revision)
    assert speech_config(args)["model"] == args.stt_model
    head.write_text(revision)
    (folder / "tokenizer.json").write_bytes(b"")
    assert speech_config(args)["model"] == args.stt_model


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="requires ffmpeg")
def test_faster_whisper_aac_padding(tmp_path):
    import subprocess

    pytest.importorskip("av")
    from plugins.stt.whisper_audio import prepare

    src = tmp_path / "test.m4a"
    for duration in ("1", "1.001", "1.5"):
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=500:duration=" + duration,
                "-ac",
                "2",
                "-c:a",
                "aac",
                str(src),
            ],
            check=True,
        )
        if duration == "1":
            wav = prepare(src, tmp_path, 1, "faster-whisper", 10)
            with wave.open(str(wav)) as stream:
                assert stream.getnframes() == 16000
        else:
            with pytest.raises(ValueError, match="duration"):
                prepare(src, tmp_path, 1, "faster-whisper", 10)


def test_cli_install_checks_ffmpeg(tmp_path, monkeypatch):
    import tomllib

    import install as installer

    model = tmp_path / "local model.bin"
    model.write_bytes(b"weights")
    called = []
    monkeypatch.setattr(
        installer,
        "provision",
        lambda a, names, deps, text: (
            called.append(tomllib.loads(text)["stt"]) or a.home / "run.py"
        ),
    )
    monkeypatch.setattr(installer, "probe", lambda name, *_: name != "ffmpeg")
    args = [
        "--home",
        str(tmp_path / "new"),
        "--modules",
        "stt",
        "--stt",
        "whisper.cpp",
        "--stt-model",
        str(model),
        "--yes",
        "--locale",
        "en",
        "--channels",
        "web",
        "--model",
        "local",
    ]
    assert installer.main(args) == 2 and not called
    monkeypatch.setattr(installer, "probe", lambda *a: True)
    assert installer.main(args) == 0
    assert called == [{"engine": "whisper.cpp", "model": str(model), "download": False}]
