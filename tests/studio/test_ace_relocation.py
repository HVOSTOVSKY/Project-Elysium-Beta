"""Reload ACE's generated files under the active library without changing the receipt."""

import json
import logging
from pathlib import Path
from unittest.mock import Mock

import pytest

from modules.studio.music.ace import AceGenerator
from modules.studio.music.cover import _check_midi

IDENT = "ace" + "2" * 20
NAMES = ("bass", "other", "drums", "vocals")


def score(note):
    track = bytes([0, 144, note, 90, 131, 96, 128, note, 0, 0, 255, 47, 0])
    return (
        bytes.fromhex("4d546864000000060000000101e04d54726b")
        + len(track).to_bytes(4, "big")
        + track
    )


def files(folder, note, layout):
    folder.mkdir(parents=True, exist_ok=True)
    master = folder / f"{IDENT}.flac"
    master.write_bytes(bytes([note]))
    midi = master.with_suffix(".mid")
    midi.write_bytes(score(note))
    _check_midi(midi)
    audio = folder / f"{IDENT}-audio" / "transcription.mid"
    audio.parent.mkdir()
    audio.write_bytes(score(note))
    stems = folder / "stems" / layout / IDENT
    stems.mkdir(parents=True)
    for name in NAMES:
        (stems / f"{name}.wav").write_bytes(bytes([note]))
    return {
        "id": IDENT,
        "status": "complete",
        "created": 1,
        "scope": "tg:21",
        "file": str(master),
        "midi": str(midi),
        "audio_midi": str(audio),
        "stem_status": "complete",
        "stem_recipe": "float-v1",
        "stems": [{"name": n, "path": str(stems / f"{n}.wav")} for n in NAMES],
    }


@pytest.fixture
def library(tmp_path):
    home = tmp_path / "Студия 2"
    generator = AceGenerator(
        home, logging.getLogger("ace"), service=Mock(), transport=Mock(), stemmer=Mock()
    )
    try:
        yield generator, tmp_path / "old/music/generations", home / "music/generations"
    finally:
        generator.close()


def save(folder, data):
    receipt = folder / f"{IDENT}.json"
    receipt.write_text(json.dumps(data), encoding="utf-8")
    return receipt


@pytest.mark.parametrize("keep", [True, False])
@pytest.mark.parametrize("action", ["get", "list", "midi", "stems"])
def test_relocated_recording(library, keep, action):
    engine, old, current = library
    data = files(old, 48, "float")
    local = files(current, 71, "float")
    if not keep:
        old.rename(old.with_name("offline"))
    receipt = save(current, data)
    before = receipt.read_bytes()
    if action == "midi":
        job = engine.export_midi(IDENT)
    elif action == "stems":
        job = engine.separate_stems(IDENT, background=False)
    elif action == "list":
        (job,) = engine.list()
    else:
        job = engine.get(IDENT)
    assert job == local
    assert Path(job["midi"]).read_bytes() == score(71)
    assert all(Path(s["path"]).read_bytes() == bytes([71]) for s in job["stems"])
    assert receipt.read_bytes() == before
    engine.stemmer.separate.assert_not_called()
    engine.service.start.assert_not_called()


def test_upload_is_external_and_legacy_stems_follow_the_library(library):
    engine, old, current = library
    data = files(old, 48, "htdemucs")
    local = files(current, 71, "htdemucs")
    external = old.parent / "my reference.wav"
    external.touch()
    data.update(file=str(external), operation="upload")
    save(current, data)
    job = engine.get(IDENT)
    assert job["file"] == str(external)
    assert job["stems"] == local["stems"] and job["midi"] == local["midi"]


def test_absent_assets_never_fall_back_to_the_original_library(library):
    engine, old, current = library
    data = files(old, 48, "float")
    current.mkdir(parents=True)
    receipt = save(current, data)
    before = receipt.read_bytes()
    job = engine.get(IDENT)
    assert not any(job.get(k) for k in ("file", "midi", "audio_midi", "stems"))
    assert job["status"] == "failed" and job["scope"] == data["scope"]
    with pytest.raises(ValueError):
        engine.export_midi(IDENT)
    with pytest.raises(ValueError):
        engine.separate_stems(IDENT, background=False)
    engine.stemmer.separate.assert_not_called()
    assert receipt.read_bytes() == before


def test_drive_letter_paths_and_trusted_storage(library, monkeypatch):
    engine, old, current = library
    data = files(old, 48, "float")
    target = old.parents[1] / "SSD with spaces"
    local = files(target / "generations", 71, "float")
    engine.home.mkdir()
    current.parent.symlink_to(target, target_is_directory=True)
    monkeypatch.setenv("ELY_MUSIC_ROOT", str(target))
    for row, key in [(data, k) for k in ("file", "midi", "audio_midi")] + [
        (r, "path") for r in data["stems"]
    ]:
        row[key] = "C:\\Games" + row[key].replace("/", "\\")
    save(current, data)
    assert engine.get(IDENT) == local


@pytest.mark.parametrize("kind", ["master", "midi", "stems", "receipt"])
def test_redirected_recording_is_unavailable(library, kind):
    engine, old, current = library
    data = files(old, 48, "float")
    files(current, 71, "float")
    save(old, data)
    save(current, data)
    path = {
        "master": IDENT + ".flac",
        "midi": IDENT + ".mid",
        "stems": f"stems/float/{IDENT}/bass.wav",
        "receipt": IDENT + ".json",
    }[kind]
    (current / path).unlink()
    (current / path).symlink_to(old / path)
    assert engine.get(IDENT)["status"] == "failed"
    assert engine.list()[0]["status"] == "failed"


@pytest.mark.parametrize("asset", ["midi", "audio_midi", "stems"])
def test_partial_copy_does_not_reuse_old_exports(library, asset):
    engine, old, current = library
    data = files(old, 48, "float")
    local = files(current, 71, "float")
    missing = local[asset][0]["path"] if asset == "stems" else local[asset]
    Path(missing).unlink()
    receipt = save(current, data)
    before = receipt.read_bytes()
    job = engine.get(IDENT)
    assert job["status"] == "complete" and job["file"] == local["file"]
    assert not job[asset]
    assert str(old) not in json.dumps(job)
    assert receipt.read_bytes() == before


def test_untrusted_library_cannot_supply_a_receipt(library, monkeypatch):
    engine, old, current = library
    monkeypatch.delenv("ELY_MUSIC_ROOT", raising=False)
    save(old, files(old, 48, "float"))
    engine.home.mkdir()
    current.parent.symlink_to(old.parent, target_is_directory=True)
    job = engine.get(IDENT)
    assert job["status"] == "failed" and "file" not in job
