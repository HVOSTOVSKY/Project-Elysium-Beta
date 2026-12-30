import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from modules.studio.video.studio import Studio


def test_seek_move(tmp_path):
    s = Studio(tmp_path)
    for name in ["a", "b"]:
        f = tmp_path / (name + ".mp4")
        subprocess.run(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=s=160x90:r=24:d=2",
                str(f),
            ],
            check=True,
        )
        s.call({"action": "import", "paths": [str(f)]})
    snap = s.call({"action": "seek", "index": -1, "time": 2.75})
    assert (
        snap["selected"] == 1 and snap["cut"] == 0.75 and Path(snap["monitor"]).exists()
    )
    assert (
        s.call({"action": "move", "index": 1, "time": 0})["clips"][0]["name"] == "b.mp4"
    )
    assert s.call({"action": "undo"})["clips"][0]["name"] == "a.mp4"


def wait(s, *, timeout=15):
    if not s._finished.wait(timeout):
        status = s.status
        s.close()
        raise AssertionError(status)
    assert not s.job
    return s.snapshot()


def fake(tmp_path):
    llm = Mock()
    llm.chat_json.return_value = {
        "title": "Маяк",
        "style": "Red lighthouse at dusk",
        "arc": "Sunset, then night",
        "shots": [
            {"title": "Вечер", "prompt": "Wide coastal shot", "link": False},
            {"title": "Огонь", "prompt": "The lamp turns on", "link": True},
        ],
    }
    return SimpleNamespace(
        ctx=SimpleNamespace(
            llm=llm, cfg=SimpleNamespace(paths=SimpleNamespace(home=tmp_path))
        ),
        plugin_of=lambda key: None,
    )


def test_plan(tmp_path):
    s = Studio(tmp_path, fake(tmp_path))
    first = s.p["id"]
    s.call({"action": "story-plan", "brief": "Маяк на закате", "seconds": 6})
    saved = wait(s)
    assert saved["id"] != first, saved["status"]
    assert [x["frames"] for x in saved["story"]["shots"]] == [72, 72]
    assert Studio(tmp_path).p["story"] == saved["story"]
    edit = s.call(
        {"action": "story-edit", "index": 1, "prompt": "A passing boat", "link": False}
    )
    assert edit["story"]["shots"][1]["prompt"] == "A passing boat"


def test_resume_retake(tmp_path, monkeypatch):
    from modules.studio.video import generator
    from modules.studio.video.render import probe

    events = []

    def synth(web, folder, d, cancel, progress, **kwargs):
        events.append(d.copy())
        if len(events) == 2:
            raise ValueError("Сбой")
        f = tmp_path / f"v{len(events)}.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=s=160x90:r=24:d=3.75",
                str(f),
            ],
            check=True,
        )
        return f

    monkeypatch.setattr(generator, "generate", synth)
    s = Studio(tmp_path, fake(tmp_path))
    s.call({"action": "story-auto", "brief": "Маяк", "seconds": 6})
    a = wait(s)
    assert len(a["clips"]) == 1 and "Сбой" in a["status"], a["status"]
    s = Studio(tmp_path, fake(tmp_path))
    s.call({"action": "story-resume"})
    # The resumed job includes a full 1080p export on shared CPU runners.
    b = wait(s, timeout=60)
    assert len(events) == 3 and events[2]["image"] and b["total"] == 6, b["status"]
    (movie,) = s.exports.glob("*.mp4")
    assert probe(movie)["length"] == 6
    frames = subprocess.check_output(
        [
            "ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames",
            "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", str(movie),
        ],
        timeout=30,
    )
    assert int(frames) == 144
    s.call({"action": "story-retake", "index": 1, "prompt": "boat", "link": False})
    c = wait(s)
    assert len(c["clips"]) == 2 and c["clips"][0]["path"] == a["clips"][0]["path"]
    assert (
        len(events) == 4
        and "boat" in events[-1]["prompt"]
        and not events[-1].get("image")
    )


def test_music_timing(tmp_path):
    from modules.studio.video import storyboard

    track = tmp_path / "beat.wav"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=d=9",
            "-af",
            "adelay=3000",
            str(track),
        ],
        check=True,
    )
    lengths = storyboard.cuts(288, str(track))
    assert sum(lengths) == 288 and 30 <= min(lengths) <= max(lengths) <= 90
    assert lengths[0] == 72


def test_long_movie(tmp_path, monkeypatch):
    import threading

    from modules.studio.video.render import probe, render

    photo = tmp_path / "red.png"
    track = tmp_path / "song.wav"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=red:s=96x54",
            "-frames:v",
            "1",
            str(photo),
        ],
        check=True,
    )
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=62", str(track)],
        check=True,
    )
    clips = [dict(probe(photo), duration=2.5)] * 24 + [probe(track)]
    real = subprocess.Popen
    calls = []

    def limited(args, *a, **kw):
        calls.append(args.count("-i"))
        assert calls[-1] <= 14
        return real(args, *a, **kw)

    monkeypatch.setattr(subprocess, "Popen", limited)
    out = tmp_path / "movie.mp4"
    render({"clips": clips, "format": 0, "fade": False}, out, True, threading.Event())
    assert len(calls) >= 3
    result = probe(out)
    assert result["sound"] and abs(result["length"] - 60) < 0.042


def test_story_music_and_invalid_plan(tmp_path):
    import wave

    audio = tmp_path / "song.wav"
    with wave.open(str(audio), "wb") as wav:
        wav.setparams((1, 2, 8000, 0, "NONE", ""))
        wav.writeframes(bytes(6 * 8000 * 2))
    s = Studio(tmp_path, fake(tmp_path))
    s.call(
        {"action": "story-plan", "brief": "Клип", "track": str(audio), "music": True}
    )
    result = wait(s)
    assert (
        result["clips"][0]["kind"] == "audio"
        and sum(x["frames"] for x in result["story"]["shots"]) == 144
    )
    s.web.ctx.llm.chat_json.return_value = None
    s.call({"action": "story-plan", "seconds": 30, "brief": "Другой сюжет"})
    assert wait(s)["id"] == result["id"]
    assert "план" in s.status


def test_ten_minutes(tmp_path):
    from modules.studio.video.storyboard import cuts

    groups = cuts(600 * 24)
    assert len(groups) == 160 and sum(groups) == 14400 and max(groups) == 90
    s = Studio(tmp_path)
    s.p["clips"] = [
        {"kind": "image", "duration": 3, "path": "/missing.png", "start": 0}
        for _ in groups
    ]
    assert len(s.call({"action": "split", "index": 0, "at": 1})["clips"]) == 161


def test_remaining_time(tmp_path):
    from modules.studio.video.storyboard import summary

    shots = [{"frames": 54}, {"frames": 54}]
    story = {"shots": shots}
    assert "3–10 мин" in summary({"shots": shots[:1]})
    shots[0].update(path=str(__file__), elapsed=670)
    assert "≈ 12 мин" in summary(story)
    shots[1].update(path=str(__file__))
    assert "мин" not in summary(story)
