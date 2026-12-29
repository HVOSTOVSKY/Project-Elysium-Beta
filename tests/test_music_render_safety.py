"""Keep completed previews isolated by score and by render, including failures."""

import logging
import subprocess
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from modules.studio.music import native, plugin
from modules.studio.music.piece import Piece
from modules.studio.music.synth import RATE, write_wav


@pytest.fixture
def studio(tmp_path, monkeypatch):
    music = plugin.MusicPlugin()
    music.home = tmp_path
    music.shelf = plugin.Shelf(tmp_path)
    music.log = logging.getLogger("music-preview")
    monkeypatch.setattr(plugin, "time", SimpleNamespace(strftime=lambda *_: "20300203-121314"))
    monkeypatch.setattr(plugin.shutil, "which", lambda _: None)
    monkeypatch.setattr(
        music, "_render_legacy",
        lambda piece, *_: (np.full((64, 2), float(piece.title), np.float32), "synth"),
    )
    return music


def peak(file):
    with wave.open(str(file), "rb") as audio:
        assert audio.getnframes() == 64
        assert audio.getframerate() == RATE
        return int.from_bytes(audio.readframes(1)[:2], "little", signed=True)


def test_repeated_preview_preserves_both_recordings(studio):
    first, second = [studio.render_files(Piece("abc", title), "синт") for title in ("0.1", "0.3")]
    assert first["wav"] != second["wav"]
    assert peak(first["wav"]) < peak(second["wav"])


def test_cleanup_does_not_own_similarly_named_scores_or_manual_files(studio):
    folder = studio.home / "music/renders"
    folder.mkdir(parents=True)
    keep = [
        folder / f"abc-2-20010101-0{i}0000.{suffix}"
        for i in range(5) for suffix in ("wav", "mp3")
    ] + [folder / "abc-01-manual.wav", folder / "abc-00.wav", folder / "abc-00.mp3"]
    for path in keep:
        path.write_bytes(b"untouched")
    results = [studio.render_files(Piece("abc", str(i/10)), "синт")["wav"] for i in range(1, 6)]
    assert all(p.is_file() and p.read_bytes() == b"untouched" for p in keep)
    assert [p.exists() for p in results] == [False, False, True, True, True]


@pytest.mark.parametrize("problem", ["exit", "timeout", "empty", "gone"])
def test_failed_conversion_still_returns_valid_wave(studio, monkeypatch, problem):
    def convert(args, **kwargs):
        path = Path(args[-1])
        if problem == "gone":
            raise FileNotFoundError("encoder")
        path.write_bytes(b"" if problem == "empty" else b"partial")
        if problem == "timeout":
            raise subprocess.TimeoutExpired("ffmpeg", 120)
        return subprocess.CompletedProcess(args, 1 if problem == "exit" else 0)

    monkeypatch.setattr(plugin.shutil, "which", lambda _: "ffmpeg")
    monkeypatch.setattr(subprocess, "run", convert)
    result = studio.render_files(Piece("Дубль", "0.2"), "синт")
    assert result["mp3"] is None
    assert peak(result["wav"]) > 0
    assert not list(result["wav"].parent.rglob("*.mp3"))


@pytest.mark.parametrize("problem", ["header", "empty", "truncated", "wrong-width"])
def test_unusable_desktop_audio_falls_back_cleanly(studio, monkeypatch, problem):
    def bad_render(binary, project, home, path):
        if problem == "header":
            path.write_bytes(b"RIFF")
        elif problem == "empty":
            write_wav(path, np.zeros((0, 2)))
        elif problem == "truncated":
            write_wav(path, np.zeros((32, 2)))
            path.write_bytes(path.read_bytes()[:-8])
        else:
            with wave.open(str(path), "wb") as audio:
                audio.setparams((2, 1, RATE, 0, "NONE", ""))
                audio.writeframes(bytes(128))

    monkeypatch.setattr(native, "executable", lambda home: Path("desktop"))
    monkeypatch.setattr(native, "render", bad_render)
    result = studio.render_files(Piece("порт", "0.2"))
    assert result["engine"] == "synth"
    assert result["rate"] == RATE
    assert peak(result["wav"]) > 0


def test_parallel_previews_are_independent(studio):
    def render(i):
        return studio.render_files(Piece("test", str(i / 10)), "синт")["wav"]

    with ThreadPoolExecutor(max_workers=3) as pool:
        outputs = list(pool.map(render, (1, 2, 3)))
    assert len(set(outputs)) == 3
    assert [peak(p) for p in outputs] == [3276, 6553, 9830]


def test_converted_pair_and_web_preview_rotate_together(studio, monkeypatch):
    def convert(args, **kwargs):
        Path(args[-1]).write_bytes(b"encoded")
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(plugin.shutil, "which", lambda _: "ffmpeg")
    monkeypatch.setattr(subprocess, "run", convert)
    attempts = [studio.render_files(Piece("Б" * 64, "0.2"), "синт") for _ in range(4)]
    assert not attempts[0]["wav"].exists() and not attempts[0]["mp3"].exists()
    for result in attempts[1:]:
        assert studio.file_bytes(result["wav"].name) == (result["wav"].read_bytes(), "audio/wav")
        assert studio.file_bytes(result["mp3"].name) == (b"encoded", "audio/mpeg")


def test_failed_render_never_publishes_partial_or_rotates(studio, monkeypatch):
    def render(binary, project, home, path):
        path.write_bytes(b"partial")
        raise ValueError("desktop failed")

    def fail(*args):
        raise ValueError("synth failed")

    previous = studio.render_files(Piece("Дубль", "0.2"), "синт")["wav"]
    monkeypatch.setattr(native, "executable", lambda home: Path("desktop"))
    monkeypatch.setattr(native, "render", render)
    monkeypatch.setattr(studio, "_render_legacy", fail)
    with pytest.raises(ValueError, match="synth failed"):
        studio.render_files(Piece("Дубль", "0.5"))
    assert list(previous.parent.rglob("*.wav")) == [previous]
    assert peak(previous) > 0


def test_previews_respect_relocated_library_and_reject_nested_link(studio, monkeypatch):
    root = studio.home / "library"
    root.mkdir()
    folder = studio.home / "music"
    try:
        folder.symlink_to(root, target_is_directory=True)
    except (NotImplementedError, OSError):
        pytest.skip("Requires directory symlinks")
    monkeypatch.setenv("ELY_MUSIC_ROOT", str(root))
    result = studio.render_files(Piece("Дубль", "0.2"), "синт")
    assert result["wav"].parent == root / "renders"
    (root / "renders").rename(root / "original")
    (root / "renders").symlink_to(root / "original", target_is_directory=True)
    with pytest.raises(ValueError):
        studio.render_files(Piece("Дубль", "0.5"), "синт")
    assert len(list((root / "original").glob("*.wav"))) == 1


def test_cleanup_ignores_legacy_names_and_other_current_scores(studio, monkeypatch):
    folder = studio.home / "music/renders"
    folder.mkdir(parents=True)
    legacy = folder / "abc-20010101-010203.wav"
    legacy.write_bytes(b"earlier export")
    nested = studio.render_files(Piece("abc-2", "0.3"), "синт")["wav"]
    monkeypatch.setattr(plugin, "time_ns", lambda: 1770000000000000000)
    previews = [studio.render_files(Piece("abc", "0.2"), "синт")["wav"] for _ in range(5)]
    assert len(set(previews)) == 5
    assert [p.exists() for p in previews] == [False, False, True, True, True]
    assert legacy.read_bytes() == b"earlier export"
    assert peak(nested) == 9830


def test_in_progress_render_is_not_visible_to_the_library(studio, monkeypatch):
    def render(binary, project, home, path):
        write_wav(path, np.full((64, 2), 0.25))
        assert not list((home / "music/renders").glob("*.wav"))

    monkeypatch.setattr(native, "executable", lambda home: Path("desktop"))
    monkeypatch.setattr(native, "render", render)
    result = studio.render_files(Piece("порт", "0.2"))
    assert peak(result["wav"]) == 8191
    assert result["engine"] == "движок студии"
