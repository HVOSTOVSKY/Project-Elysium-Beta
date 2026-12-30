"""Only complete, verified renders may replace a previous movie."""

import subprocess
import threading
from pathlib import Path

import pytest

from modules.studio.video import render as video
from modules.studio.video.studio import Studio


def make_clip(path, seconds):
    subprocess.run(
        [
            "ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
            f"testsrc2=size=96x72:rate=24:duration={seconds}", "-c:v", "libx264",
            "-threads", "1", "-movflags", "+faststart", str(path),
        ],
        check=True,
        timeout=20,
    )


@pytest.mark.parametrize("damage", ["shorter", "last_half_second", "broken", "past_end"])
def test_invalid_take_cannot_finish_agent_export(tmp_path, damage):
    path = tmp_path / "Кадр 1.mp4"
    make_clip(path, 5)
    s = Studio(tmp_path)
    s.call({"action": "import", "paths": [str(path)]})
    if damage == "past_end":
        s.call({"action": "edit", "index": 0, "start": 4, "duration": 1})
    if damage == "broken":
        raw = path.read_bytes()
        path.write_bytes(raw[: int(len(raw) * 0.43)])
    else:
        make_clip(path, 4.5 if damage == "last_half_second" else 1)
    with pytest.raises(ValueError):
        s.render_file(True)
    assert not s.job and s._finished.is_set()
    assert not s.status.startswith("Готово")
    assert not list(s.exports.iterdir())
    make_clip(path, 5)
    result = Path(s.render_file(True))
    assert video.probe(result)["length"] == (1 if damage == "past_end" else 5)


@pytest.mark.parametrize("failure", ["empty", "short", "part", "join", "no_audio", "changed"])
def test_success_exit_does_not_publish_incomplete_media(tmp_path, monkeypatch, failure):
    source = tmp_path / "take.mp4"
    make_clip(source, 1)
    clip = video.probe(source)
    if failure == "no_audio":
        clip["sound"] = True
    many = failure in ("part", "join")
    clips = [dict(clip, duration=0.25)] * 13 if many else [clip]
    project = {"clips": clips, "format": 0, "fade": False}
    dest = tmp_path / "keep.mp4"
    previous = b"an earlier export"
    dest.write_bytes(previous)
    execute = video._execute
    reached = []

    def incomplete(args, tmp, cancel):
        path = Path(args[-1])
        if failure == "join" and path.name != "movie.mp4":
            execute(args, tmp, cancel)
            return
        reached.append(path.name)
        if failure == "empty":
            path.touch()
        elif failure == "changed":
            execute(args, tmp, cancel)
            source.touch()
        else:
            make_clip(path, 1 if failure == "no_audio" else 0.25)

    monkeypatch.setattr(video, "_execute", incomplete)
    with pytest.raises(ValueError):
        video.render(project, dest, True, threading.Event())
    assert reached == [{"join": "movie.mp4", "part": "render.mov"}.get(failure, "render.mp4")]
    assert dest.read_bytes() == previous
    assert set(tmp_path.iterdir()) == {source, dest}


@pytest.mark.parametrize("change", ["source", "replaced", "truncated", "missing"])
def test_preview_reuses_only_unchanged_files(tmp_path, monkeypatch, change):
    import os
    from unittest.mock import Mock

    from modules.studio.video import studio

    source = tmp_path / "take.mp4"
    make_clip(source, 2)
    session = Studio(tmp_path)
    session.call({"action": "import", "paths": [str(source)]})
    render = Mock(wraps=video.render)
    monkeypatch.setattr(studio, "render", render)

    def preview():
        session.call({"action": "preview"})
        assert session._finished.wait(15)
        return session.call({"action": "state"})["play"]

    result = Path(preview())
    assert video.probe(result)["length"] == 2
    assert preview() == str(result)
    assert render.call_count == 1
    keep = result.read_bytes()
    if change == "source":
        stamp = source.stat()
        fresh = tmp_path / "shorter.mp4"
        make_clip(fresh, 1)
        os.utime(fresh, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        fresh.replace(source)
        assert source.stat().st_mtime_ns == stamp.st_mtime_ns
        assert not preview()
        assert not session.status.startswith("Готово")
        assert result.read_bytes() == keep
        make_clip(source, 2)
    elif change == "replaced":
        stamp = result.stat()
        replacement = tmp_path / "replacement.mp4"
        replacement.write_bytes(bytes(len(keep)))
        os.utime(replacement, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        replacement.replace(result)
    elif change == "truncated":
        result.write_bytes(b"")
    else:
        result.unlink()
    assert preview() == str(result)
    assert video.probe(result)["length"] == 2
    assert preview() == str(result)
    assert render.call_count == (3 if change == "source" else 2)
