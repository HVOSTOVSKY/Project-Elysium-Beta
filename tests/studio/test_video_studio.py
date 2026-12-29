import subprocess

import pytest

from modules.studio.video.render import probe, render
from modules.studio.video.studio import Studio


def test_cut_and_reopen(tmp_path):
    movie = tmp_path / "a.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=160x90:d=2",
            str(movie),
        ],
        check=True,
    )
    studio = Studio(tmp_path)
    state = studio.call({"action": "import", "paths": [str(movie)]})
    state = studio.call({"action": "split", "index": 0, "at": 0.8})
    assert [c["duration"] for c in state["clips"]] == [0.8, 1.2]
    assert Studio(tmp_path).call({"action": "state"})["clips"][1]["start"] == 0.8
    assert len(studio.call({"action": "undo"})["clips"]) == 1
    with pytest.raises(ValueError):
        studio.call({"action": "edit", "index": 0, "duration": -1})
    assert movie.exists()


def test_export_timeline(tmp_path):
    import json
    import threading

    photo = tmp_path / "cover.png"
    sound = tmp_path / "voice.wav"
    video = tmp_path / "input.mp4"

    def create(*args):
        subprocess.run(
            ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", *args], check=True
        )

    create("color=c=blue:s=320x200", "-frames:v", "1", str(photo))
    create("sine=f=800:d=5", str(sound))
    create("testsrc2=s=240x180:d=1", "-f", "lavfi", "-i", "sine=f=311:d=1", str(video))
    clips = [probe(p) for p in (photo, video, sound)]
    clips[0].update(duration=1, caption="Привет, Элиза! '100%': [кадр]")
    clips[2].update(offset=0.5, gain=50)
    project = {"clips": clips, "format": 1, "fade": True}
    target = tmp_path / "test.mp4"
    render(project, target, True, threading.Event())
    info = json.loads(
        subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(target)]
        )
    )
    v, a = info["streams"]
    assert (v["width"], v["height"], v["codec_name"], a["codec_name"]) == (
        360,
        640,
        "h264",
        "aac",
    )
    assert abs(float(v["duration"]) - 2) < 0.05
    assert abs(float(a["duration"]) - 2) < 0.05
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(ValueError, match="Остановлено"):
        render(project, tmp_path / "stop.mp4", False, cancel)
    assert not (tmp_path / "stop.mp4").exists()


def test_h3_restore(tmp_path, monkeypatch):
    import threading
    from types import SimpleNamespace
    from unittest.mock import Mock

    from modules.studio.video import generator

    models = Mock(current="chat")
    models.alive.side_effect = [True, False]
    models.swap_to.return_value = (True, "", 1)
    web = SimpleNamespace(
        plugin_of=lambda name: models,
        ctx=SimpleNamespace(cfg=SimpleNamespace(paths=SimpleNamespace(home=tmp_path))),
    )
    monkeypatch.setattr(generator, "command", lambda *args: ["false"])
    with pytest.raises(ValueError, match="sd-cli"):
        generator.generate(
            web, tmp_path, {"prompt": "sea"}, threading.Event(), lambda msg: None
        )
    models.swap_to.assert_called_once_with("chat")
    models.reset_mock()
    models.alive.side_effect = [False]
    with pytest.raises(ValueError, match="sd-cli"):
        generator.generate(
            web, tmp_path, {"prompt": "sea"}, threading.Event(), lambda msg: None
        )
    models.swap_to.assert_not_called()
    models.release_vram.assert_not_called()


def test_missing_source(tmp_path):
    import threading

    studio = Studio(tmp_path)
    photo = tmp_path / "frame.png"
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=s=32x32",
            "-frames:v",
            "1",
            str(photo),
        ],
        check=True,
    )
    studio.call({"action": "import", "paths": [str(photo)]})
    photo.rename(tmp_path / "moved.png")
    assert Studio(tmp_path).snapshot()["clips"][0]["thumb"] == ""
    with pytest.raises(ValueError, match="Нет исходника"):
        render(studio.p, tmp_path / "missing.mp4", False, threading.Event())


def test_h3_pair(tmp_path):
    from types import SimpleNamespace

    from modules.studio.video.generator import FILES, command

    web = SimpleNamespace(
        ctx=SimpleNamespace(cfg=SimpleNamespace(paths=SimpleNamespace(home=tmp_path))),
        plugin_of=lambda name: SimpleNamespace(workdir=tmp_path),
    )
    binary = tmp_path / "engines/sd-h3/sd-cli"
    binary.parent.mkdir(parents=True)
    binary.touch(mode=0o755)
    for rel in FILES.values():
        path = tmp_path / "models" / rel
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(b"stub")
    first, last = tmp_path / "a.png", tmp_path / "b.png"
    first.touch()
    last.touch()
    args = command(
        web,
        {"image": first, "end": last, "prompt": "waves", "seed": 0, "portrait": True},
        tmp_path / "out.mp4",
    )
    for key, value in [
        ("--init-img", str(first)),
        ("--end-img", str(last)),
        ("-W", "320"),
        ("-H", "576"),
        ("-s", "0"),
        ("--sigmas", "hyperflow-h3-flash-6"),
    ]:
        assert args[args.index(key) + 1] == value




def test_video_job_failure_visible_and_logged(tmp_path, caplog, monkeypatch):
    from modules.studio.video import studio

    def fail(*args):
        raise RuntimeError("render failed")

    monkeypatch.setattr(studio, "render", fail)
    session = Studio(tmp_path)
    session.run("preview", {})
    assert session.status == "render failed" and not session.job
    assert "preview" in caplog.text and "render failed" in caplog.text
