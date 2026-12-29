"""Keep studio projects consistent during edits, conflicts and recovery."""

import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Barrier

import pytest

from modules.studio.design.docs import Conflict, Docs
from modules.studio.music.patch import FACTORY, PresetShelf
from modules.studio.music.piece import ConflictError, Piece, Shelf
from modules.studio.music.samples import Library
from modules.studio.video.studio import Studio


def test_monotonic_audio_versions_even_on_clock_jump(tmp_path, monkeypatch):
    monkeypatch.setattr("time.time", lambda: 1659000022.522)
    shelf = Shelf(tmp_path)
    piece = shelf.save(Piece("alpha", "A"))
    first = piece.updated
    for index in range(4):
        piece.title = f"B{index}"
        shelf.save(piece, piece.updated)
    assert len(shelf.versions(piece.id)) == 4
    with pytest.raises(ConflictError):
        shelf.save(piece, first)


@pytest.mark.parametrize("kind", ["music", "design"])
def test_concurrent_save_has_one_winner(tmp_path, kind):
    gate = Barrier(4)
    if kind == "music":
        value = Shelf(tmp_path).save(Piece("alpha", "A"))
        stamp = value.updated
    else:
        value = Docs(tmp_path).new("first")
        stamp = value["updated"]

    def edit(i):
        item = deepcopy(value)
        gate.wait(timeout=5)
        try:
            if kind == "music":
                item.title = str(i)
                Shelf(tmp_path).save(item, stamp)
            else:
                item["title"] = str(i)
                Docs(tmp_path).save(item, stamp)
        except (Conflict, ConflictError):
            return False
        return True

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sum(pool.map(edit, range(4))) == 1


def test_nonfinite_and_malformed_studio_documents(tmp_path):
    docs = Docs(tmp_path)
    doc = docs.new("Test")
    assert not docs.action({"action": "save", "doc": doc, "expect": float("nan")})[
        "saved"
    ]
    file = docs.root / doc["id"] / "doc.json"
    for invalid in ("null", "[]", '{"pages":[null]}'):
        file.write_text(invalid)
        assert docs.list() == []
        with pytest.raises(ValueError):
            docs.save(doc, doc["updated"])
        assert file.read_text() == invalid


def test_music_rejects_nonfinite_and_stale_deleted_project(tmp_path):
    shelf = Shelf(tmp_path)
    piece = shelf.save(Piece("alpha", "A"))
    with pytest.raises(ValueError):
        shelf.save(piece, float("nan"))
    shelf.path(piece.id).rename(tmp_path / "previous.json")
    with pytest.raises(ConflictError):
        shelf.save(piece, piece.updated)


def test_failed_serialization_keeps_audio_revision(tmp_path):
    shelf = Shelf(tmp_path)
    piece = shelf.save(Piece("alpha", "A"))
    stamp = piece.updated
    piece.tempo = float("inf")
    with pytest.raises(ValueError):
        shelf.save(piece, stamp)
    assert piece.updated == stamp
    assert not shelf.versions(piece.id)


def test_factory_name_save_is_accessible(tmp_path):
    shelf = PresetShelf(tmp_path)
    name = next(iter(FACTORY))
    original = shelf.get(name)
    stored = shelf.save(dict(original, name=name))
    assert stored.casefold() != name.casefold()
    assert shelf.get(stored)["name"] == stored
    assert shelf.get(name) == original


def test_legacy_preset_with_special_chars(tmp_path):
    shelf = PresetShelf(tmp_path)
    shelf.dir.mkdir(parents=True)
    (shelf.dir / "user@1.json").write_text('{"name":"user@1"}')
    assert shelf.get("user@1")["name"] == "user@1"


def test_sample_preserves_extension_and_rejects_symlink(tmp_path):
    lib = Library(tmp_path)
    rel = lib.save("z" * 90 + ".wav", b"raw")
    assert rel.endswith(".wav")
    outside = tmp_path / "other"
    outside.mkdir()
    (lib.root / "link").symlink_to(outside)
    with pytest.raises(ValueError):
        lib.save("demo.wav", b"raw", "link")
    assert not list(outside.iterdir())


@pytest.mark.parametrize(
    "bad", [None, [], {"clips": [None]}, {"clips": [{"kind": "image"}]}]
)
def test_broken_active_video_does_not_break_gallery(tmp_path, bad):
    studio = Studio(tmp_path)
    studio.commit(studio.p)
    key = studio.p["id"]
    file = studio.projects / (key + ".json")
    broken = json.dumps(dict(bad, id=key) if isinstance(bad, dict) else bad)
    file.write_text(broken)
    snapshot = Studio(tmp_path).snapshot()
    assert snapshot["id"] != key
    assert not snapshot["projects"]
    assert file.read_text() == broken


def test_legacy_video_defaults(tmp_path):
    studio = Studio(tmp_path)
    key = studio.p["id"]
    (studio.projects / (key + ".json")).write_text(json.dumps({"clips": [], "id": key}))
    (studio.base / "active").write_text(key)
    assert Studio(tmp_path).snapshot()["selected"] == -1


def test_archive_sorts_across_rounding_to_next_second(tmp_path, monkeypatch):
    import json

    monkeypatch.setattr("time.time", lambda: 1659000022.9987)
    shelf = Shelf(tmp_path)
    piece = shelf.save(Piece("alpha", "first"))
    for title in ("second", "third"):
        piece.title = title
        shelf.save(piece, piece.updated)
    assert [json.loads(p.read_text())["title"] for p in shelf.versions("alpha")] == [
        "second",
        "first",
    ]


def test_preset_catalog_scans_once_and_reports_corrupt_files(tmp_path, monkeypatch):
    shelf = PresetShelf(tmp_path)
    shelf.save({"name": "valid"})
    (shelf.dir / "broken.json").write_text("{")
    calls = []
    names = shelf.names
    monkeypatch.setattr(shelf, "names", lambda: calls.append(1) or names())
    presets, errors = shelf.catalog()
    assert calls == [1] and set(errors) == {"broken"}
    assert set(presets) == set(FACTORY) | {"valid"}
    assert presets["valid"]["name"] == "valid"
    with pytest.raises(ValueError):
        shelf.get("broken")


@pytest.mark.parametrize("kind", ["thumb", "wave"])
def test_video_cache_retries_after_partial_output(tmp_path, monkeypatch, kind):
    import subprocess
    from pathlib import Path

    from modules.studio.video.render import thumbnail
    from modules.studio.video.tracks import waveform

    source = tmp_path / "a.mp4"
    source.write_bytes(b"source")
    clip = {
        "path": str(source),
        "start": 0,
        "duration": 1,
        "sound": True,
        "kind": "video",
    }
    cache = tmp_path / "previews"
    cache.mkdir()
    capture = thumbnail if kind == "thumb" else waveform
    attempts = []

    def encode(args, **kwargs):
        output = Path(args[-1])
        attempts.append(output)
        output.write_bytes(b"partial" if len(attempts) == 1 else b"complete")
        if len(attempts) == 1:
            raise subprocess.TimeoutExpired(args, 5)

    monkeypatch.setattr(subprocess, "run", encode)
    assert capture(clip, cache) == ""
    result = Path(capture(clip, cache))
    assert result.read_bytes() == b"complete"
    assert capture(clip, cache) == str(result)
    assert len(attempts) == 2


@pytest.mark.parametrize("kind", ["thumb", "wave"])
def test_video_cache_does_not_publish_empty_output(tmp_path, monkeypatch, kind):
    import subprocess

    from modules.studio.video.render import thumbnail
    from modules.studio.video.tracks import waveform

    source = tmp_path / "a.mp4"
    source.write_bytes(b"data")
    clip = {
        "path": str(source),
        "start": 0,
        "duration": 1,
        "sound": True,
        "kind": "video",
    }
    capture = thumbnail if kind == "thumb" else waveform
    monkeypatch.setattr(
        subprocess, "run", lambda *args, **kwargs: subprocess.CompletedProcess(args, 0)
    )
    assert capture(clip, tmp_path) == ""
