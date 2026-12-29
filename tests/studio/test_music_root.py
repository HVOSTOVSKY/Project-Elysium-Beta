"""The owner can relocate the score folder without trusting links inside it."""

import json

import pytest

from modules.studio.music.piece import Piece, Shelf


@pytest.fixture
def library(tmp_path, monkeypatch):
    root = tmp_path / "drive" / "Scores"
    root.mkdir(parents=True)
    home = tmp_path / "profile"
    home.mkdir()
    try:
        (home / "music").symlink_to(root, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory symlink support required")
    monkeypatch.setenv("ELY_MUSIC_ROOT", str(root))
    return home, root


def test_save_version_and_rollback(library):
    home, root = library
    shelf = Shelf(home)
    piece = shelf.save(Piece("test", "First"))
    original = (root / "test.json").read_bytes()
    piece.title = "Second"
    shelf.save(piece, expect=piece.updated)
    (saved,) = shelf.versions("test")
    assert saved.read_bytes() == original

    shelf.save(Piece.from_json(json.loads(original)), expect=piece.updated)
    assert shelf.load("test").title == "First"


@pytest.mark.parametrize("value", ["", ".", "wrong", "alias"])
def test_only_explicit_exact_root(library, monkeypatch, value):
    home, root = library
    if value == "wrong":
        value = str(root.parent)
    if value == "alias":
        alias = root.parent / "alias"
        alias.symlink_to(root, target_is_directory=True)
        value = str(alias)
    monkeypatch.setenv("ELY_MUSIC_ROOT", value)
    with pytest.raises(ValueError):
        Shelf(home).save(Piece("blocked", "Test"))
    assert not (root / "blocked.json").exists()


def test_no_redirect_after_open(library):
    home, root = library
    shelf = Shelf(home)
    other = root.parent / "other"
    other.mkdir()
    (home / "music").unlink()
    (home / "music").symlink_to(other, target_is_directory=True)
    with pytest.raises(ValueError):
        shelf.save(Piece("blocked", "Test"))
    assert not (other / "blocked.json").exists()
    assert not (root / "blocked.json").exists()


def test_nested_links_are_still_rejected(library):
    home, root = library
    shelf = Shelf(home)
    piece = shelf.save(Piece("test", "First"))
    outside = root.parent / "outside"
    outside.mkdir()
    (root / "history").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError):
        shelf.save(piece)
    (root / "out.json").symlink_to(outside / "test.json")
    with pytest.raises(ValueError):
        shelf.save(Piece("out", "X"))
    assert not list(outside.iterdir())


def test_regular_profile_ignores_another_profiles_override(library):
    _, root = library
    shelf = Shelf(root.parent / "independent")
    shelf.save(Piece("local", "Local"))
    assert shelf.load("local").title == "Local"
    assert not (root / "local.json").exists()


def test_sampler_render_in_relocated_library(library, tmp_path):
    import math
    import os
    import struct
    import wave
    from pathlib import Path

    from modules.studio.music import native
    from modules.studio.music.piece import Note, SAMPLER, Track

    binary = os.environ.get("ELYSIUM_TEST_DAW_BINARY")
    if not binary:
        pytest.skip("Requires ELYSIUM_TEST_DAW_BINARY")
    home, root = library
    audio = root / "samples" / "Тест" / "kick.wav"
    audio.parent.mkdir(parents=True)
    with wave.open(str(audio), "wb") as writer:
        writer.setparams((1, 2, 48000, 0, "NONE", ""))
        writer.writeframes(b"".join(
            struct.pack("<h", int(15000 * math.sin(i * math.tau / 480)))
            for i in range(4800)
        ))
    track = Track("Kick", SAMPLER, notes=[Note(60, 0, 1)], sample="Тест/kick.wav")
    shelf = Shelf(home)
    shelf.save(Piece("beat", "Beat", tracks=[track]))
    song = shelf.load("beat")
    output = tmp_path / "mix.wav"
    native.render(Path(binary), song, home, output)
    with wave.open(str(output)) as mix:
        assert mix.getframerate() == 48000
        assert any(mix.readframes(4800))
    original = output.read_bytes()
    audio.unlink()
    with pytest.raises(ValueError, match=r"kick\.wav"):
        native.render(Path(binary), song, home, output)
    assert output.read_bytes() == original


@pytest.mark.parametrize("sample", ["", "missing.wav"])
def test_legacy_render_cannot_drop_an_active_sampler(sample):
    from modules.studio.music import synth
    from modules.studio.music.piece import Note, SAMPLER, Track

    track = Track("Kick", SAMPLER, notes=[Note(60, 0, 1)], sample=sample)
    song = Piece("beat", "Beat", tracks=[track])
    with pytest.raises(ValueError, match="Kick"):
        synth.render(song, library=None)
