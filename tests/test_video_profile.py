"""A copied edit should never render the original profile's studio files."""

import json
import shutil
from pathlib import Path

import pytest

from modules.studio.video.studio import Studio

SCENE = "generated/" + "a" * 32 + ".mp4"
ENHANCED = "enhanced/" + "b" * 64 + ".mp4"
SCORE = "assets/" + "c" * 32 + ".ogg"


def copied(tmp_path):
    old, new = tmp_path / "Первая версия", tmp_path / "Вторая версия"
    s = Studio(old)
    doc = s.p
    scene, hd, song = (s.base / f for f in (SCENE, ENHANCED, SCORE))
    for path in (scene, hd, song):
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"old")
    doc["clips"] = [
        {
            "kind": "video",
            "path": str(hd),
            "original": str(scene),
            "duration": 1,
            "upscaler": 1,
        },
        {"kind": "audio", "path": str(scene), "duration": 1},
        {"kind": "audio", "path": str(song), "duration": 1},
    ]
    doc["story"] = {
        "shots": [{"path": str(scene), "frames": 24}],
        "track": doc["clips"][-1],
    }
    s.commit(doc)
    shutil.copytree(old, new)
    return old, new, new / "video/projects" / (doc["id"] + ".json")


@pytest.mark.parametrize(
    "target", ["enhanced", "original", "audio", "soundtrack", "shot", "track"]
)
def test_relocate_owned_files(tmp_path, target):
    _, new, path = copied(tmp_path)
    original, stamp = path.read_bytes(), path.stat().st_mtime_ns
    s = Studio(new)
    hd, audio, soundtrack = s.p["clips"]
    track = s.p["story"]["track"]
    entry, key, rel = {
        "enhanced": (hd, "path", ENHANCED),
        "original": (hd, "original", SCENE),
        "audio": (audio, "path", SCENE),
        "soundtrack": (soundtrack, "path", SCORE),
        "shot": (s.p["story"]["shots"][0], "path", SCENE),
        "track": (track, "path", SCORE),
    }[target]
    assert Path(entry[key]) == new / "video" / rel
    assert s.load(path.stem) == s.p
    assert path.read_bytes() == original and path.stat().st_mtime_ns == stamp


def test_relocate_missing_scene_never_uses_old_file(tmp_path, monkeypatch):
    old, new, path = copied(tmp_path)
    (new / "video" / SCENE).unlink()
    paths = []
    exists = Path.is_file

    def checked(file):
        paths.append(file)
        return exists(file)

    monkeypatch.setattr(Path, "is_file", checked)
    s = Studio(new)
    assert s.p["id"] == path.stem
    assert not any(f.is_relative_to(old) for f in paths)
    assert not Path(s.p["clips"][0]["original"]).exists()
    assert "0/1" in s.snapshot()["summary"]
    (new / "video" / SCENE).write_bytes(b"restored")
    assert "1/1" in s.snapshot()["summary"]


def test_relocate_commit_after_adoption_and_reject_concurrent_edit(tmp_path):
    old, new, path = copied(tmp_path)
    (new / "video/active").unlink()
    s = Studio(new)
    other = Studio(new)
    doc = s.load(path.stem)
    s.commit(doc)
    assert str(old) not in path.read_text()
    latest = path.read_bytes()
    assert json.loads(latest) == doc
    stale = other.load(path.stem)
    s.commit(dict(doc, title="Final"))
    with pytest.raises(ValueError, match="изменился"):
        other.commit(stale)
    assert Studio(new).p["title"] == "Final"


@pytest.mark.parametrize(
    "rel",
    [
        "exports/vid0123456789ab.mp4",
        "exports/sketch-" + "3" * 32 + ".mp4",
        "assets/" + "1" * 32 + ".png",
    ],
)
def test_output_windows_path_is_rebased(tmp_path, rel):
    _, new, path = copied(tmp_path)
    doc = json.loads(path.read_bytes())
    doc["clips"][0]["path"] = "C:\\Old Profile\\video\\" + rel.replace("/", "\\")
    path.write_text(json.dumps(doc))
    assert Path(Studio(new).p["clips"][0]["path"]) == new / "video" / rel


@pytest.mark.parametrize(
    "rel",
    [
        "video/generated/my scene.mp4",
        SCENE,
        "music/exports/vid0123456789ab.mp4",
        "video/assets/песня.ogg",
        "video/exports/my own edit.mp4",
        "video/enhanced/a.mp4",
    ],
)
def test_output_external_paths_are_not_matched_by_name(tmp_path, rel):
    _, new, path = copied(tmp_path)
    file = tmp_path / "Archive" / rel
    doc = json.loads(path.read_bytes())
    doc["clips"][0].update(path=str(file), original=str(file))
    path.write_text(json.dumps(doc))
    clip = Studio(new).p["clips"][0]
    assert clip["path"] == clip["original"] == str(file)


@pytest.mark.parametrize("folder", [True, False])
def test_output_symlink_is_not_a_missing_scene_fallback(tmp_path, folder):
    old, new, path = copied(tmp_path)
    rel = Path("video") / SCENE
    (new / rel).unlink()
    if folder:
        rel = rel.parent
        (new / rel).rmdir()
    (new / rel).symlink_to(old / rel, target_is_directory=folder)
    before = path.read_bytes()
    session = Studio(new)
    assert session.p["id"] != path.stem
    with pytest.raises(ValueError, match="Ссылка"):
        session.load(path.stem)
    assert path.read_bytes() == before


def test_output_change_then_undo_after_copy(tmp_path, monkeypatch):
    old, new, path = copied(tmp_path)
    monkeypatch.setattr("modules.studio.video.studio.thumbnail", lambda *_: "")
    session = Studio(new)
    stale = Studio(new)
    session.call({"action": "rename", "title": "Movie"})
    with pytest.raises(ValueError, match="изменился"):
        stale.call({"action": "rename", "title": "Stale!"})
    session.call({"action": "undo"})
    assert session.p["title"] != "Movie"
    assert str(old) not in path.read_text()
    assert Studio(new).p == session.p


def test_output_user_chosen_import_does_not_switch_after_reopen(tmp_path, monkeypatch):
    file = tmp_path / "Another" / "video" / SCENE
    file.parent.mkdir(parents=True)
    file.write_bytes(b"explicit choice")
    session = Studio(tmp_path / "Selected")

    def probe(path):
        return {
            "kind": "video",
            "path": str(path),
            "duration": 1,
            "start": 0,
            "offset": 0,
        }

    monkeypatch.setattr("modules.studio.video.studio.probe", probe)
    monkeypatch.setattr("modules.studio.video.studio.thumbnail", lambda *_: "")
    session.call({"action": "import", "paths": [str(file)]})
    assert Studio(session.base.parent).p["clips"][0]["path"] == str(file)


def test_inbox_new_project_reopens_in_current_profile(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    s = Studio(old)
    source = s.base / "import" / "Первый план.mp4"
    source.parent.mkdir()
    source.write_bytes(b"A")
    s.p["clips"] = [{"kind": "video", "duration": 1, "path": str(source)}]
    s.commit(s.p)
    shutil.copytree(old, new)
    local = new / "video/import" / source.name
    local.write_bytes(b"B")
    assert Path(Studio(new).p["clips"][0]["path"]).read_bytes() == b"B"
    raw = s.projects / (s.p["id"] + ".json")
    raw.write_text(json.dumps(s.p))
    assert Studio(old).p["clips"][0]["path"] == str(source)


def test_inbox_unmarked_arbitrary_external_is_unchanged(tmp_path):
    _, new, path = copied(tmp_path)
    doc = json.loads(path.read_bytes())
    external = tmp_path / "Pictures/video/import/story.mp4"
    doc["clips"][0]["path"] = str(external)
    path.write_text(json.dumps(doc))
    assert Studio(new).p["clips"][0]["path"] == str(external)


@pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="FFmpeg"
)
def test_render_uses_local_scene_for_monitor_and_export(tmp_path):
    import subprocess

    def ff(*args):
        return subprocess.check_output(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-filter_threads",
                "1",
                "-threads",
                "1",
                *args,
            ]
        )

    def source(path, color):
        ff(
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color={color}:s=256x144:r=24:d=0.5",
            "-threads",
            "1",
            "-pix_fmt",
            "yuv420p",
            "-c:v",
            "mpeg4",
            str(path),
        )

    old, new = tmp_path / "old", tmp_path / "new"
    s = Studio(old)
    source(s.base / SCENE, "red")
    s.call({"action": "import", "paths": [str(s.base / SCENE)]})
    shutil.copytree(old, new)
    local = new / "video" / SCENE
    source(local, "blue")
    session = Studio(new)
    state = session.snapshot()
    exported = session.render_file(False)
    for filename in (state["monitor"], state["clips"][0]["thumb"], exported):
        r, g, b = ff(
            "-i",
            filename,
            "-vf",
            "crop=32:32,scale=1:1",
            "-frames:v",
            "1",
            "-pix_fmt",
            "rgb24",
            "-c:v",
            "rawvideo",
            "-threads",
            "1",
            "-f",
            "rawvideo",
            "-",
        )
        assert b > 220 and r < 30 and g < 30
    local.unlink()
    assert session.snapshot()["monitor"] == ""
    with pytest.raises(ValueError, match="Нет исходника"):
        session.render_file(False)
    assert Path(exported).is_file()


def sketch_copy(tmp_path):
    job = "f" * 32
    old = tmp_path / "А"
    new = tmp_path / "Б"
    s = Studio(old)
    frame = Path("studios/sketches") / job / "shot1.png"
    voice = frame.with_name("speech.ogg")
    song = Path("renders") / f"sketch-{job}.wav"
    tracks = [old / frame, old / voice, tmp_path / "Библиотека 1" / song]
    for path in tracks:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"original")
    clips = [
        {"kind": kind, "path": str(path), "duration": 3}
        for kind, path in zip(("image", "audio", "audio"), tracks, strict=True)
    ]
    # The coordinator writes plain timeline JSON, independently of the editor.
    s.p.update(clips=clips, story={"track": clips[-1], "shots": [{"frames": 72}]})
    key = s.p["id"]
    (s.projects / f"{key}.json").write_text(json.dumps(s.p))
    shutil.copytree(old, new)
    return new, key, frame, voice, song


def test_copied_sketch_voice_and_relocated_score(tmp_path, monkeypatch):
    new, key, frame, voice, song = sketch_copy(tmp_path)
    library = tmp_path / "Библиотека 2"
    (library / song).parent.mkdir(parents=True)
    (library / song).write_bytes(b"local mix")
    (new / voice).write_bytes(b"local voice")
    (new / frame).unlink()
    (new / "music").symlink_to(library, target_is_directory=True)
    monkeypatch.setenv("ELY_MUSIC_ROOT", str(library))
    s = Studio(new)
    doc = s.load(key)
    image, speech, score = (Path(item["path"]) for item in doc["clips"])
    assert image == new / frame and not image.exists()
    assert speech.read_bytes() == b"local voice"
    assert score.read_bytes() == b"local mix"
    assert str(score) == doc["story"]["track"]["path"]
    s.commit(doc)
    assert Studio(new).p == doc
    monkeypatch.delenv("ELY_MUSIC_ROOT")
    with pytest.raises(ValueError, match="Ссылка"):
        s.load(key)


@pytest.mark.parametrize("redirect", ["studios", "voice", "loop"])
def test_copied_sketch_refuses_nested_links(tmp_path, redirect):
    new, key, frame, voice, song = sketch_copy(tmp_path)
    if redirect == "studios":
        (new / "studios").rename(new / "away")
        (new / "studios").symlink_to(new / "away", target_is_directory=True)
    else:
        (new / voice).unlink()
        (new / voice).symlink_to(new / (voice if redirect == "loop" else frame))
    s = Studio(new)
    with pytest.raises(ValueError, match="Ссылка"):
        s.load(key)


def test_sketch_explicit_import_survives_profile_change(tmp_path):
    new, key, frame, voice, song = sketch_copy(tmp_path)
    s = Studio(new)
    doc = s.load(key)
    s.commit(doc)
    external = tmp_path / "Примеры" / voice
    external.parent.mkdir(parents=True)
    external.write_bytes(b"outtake")
    doc["clips"].append({"path": str(external), "kind": "audio", "duration": 1})
    s.commit(doc)
    last = tmp_path / "В"
    shutil.copytree(new, last)
    restored = Studio(last).p
    assert Path(restored["clips"][1]["path"]) == last / voice
    assert Path(restored["clips"][-1]["path"]) == external


def test_unmarked_external_sketch_pair_stays_external(tmp_path):
    new, key, frame, voice, song = sketch_copy(tmp_path)
    s = Studio(new)
    path = s.projects / (key + ".json")
    doc = json.loads(path.read_bytes())
    # An old manual import can contain both the reference image and its mix.
    # It lacks the automatic edit's music storyboard.
    del doc["story"]
    path.write_text(json.dumps(doc))
    assert [c["path"] for c in s.load(key)["clips"]] == [
        c["path"] for c in doc["clips"]
    ]
