"""An installed music → design → timeline session using a real offline renderer."""

import json
import os
import shutil
import subprocess
import time
import wave
from contextlib import closing
from pathlib import Path

import pytest
from test_workstation_port import prepare

from ely.app import App
from ely.core.scope import reset_role, set_role


def test_last_train_sketch(tmp_path, monkeypatch):
    image = pytest.importorskip("PIL.Image")
    binary = os.environ.get("ELYSIUM_TEST_DAW_BINARY")
    if not binary or not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("Requires ELYSIUM_TEST_DAW_BINARY, FFmpeg and ffprobe")
    cfg = prepare(tmp_path, monkeypatch, "local_web music video design studios")
    other = tmp_path.parent / (tmp_path.name + "-other")
    renderer = tmp_path / "bin" / ("elysium-desktop.exe" if os.name == "nt" else "elysium-desktop")
    renderer.parent.mkdir(exist_ok=True)
    shutil.copy2(binary, renderer)
    monkeypatch.delenv("ELYSIUM_DESKTOP_RENDERER", raising=False)
    monkeypatch.setenv("ELY_HOME", str(other))
    with closing(App(cfg)) as app:
        studios = app.registry.plugins["studios"].instance
        video = app.registry.plugins["video"].instance
        first = video.studio.p["id"]
        role = set_role("admin")
        try:
            response = studios.studio_sketch(
                "Last Train", style="pulse", seed=23, video=True
            )
            job = json.loads(response)["id"]
            deadline = time.monotonic() + 300
            while True:
                result = json.loads(studios.studio_sketch_status(job))
                if result["status"] in ("complete", "failed"):
                    break
                assert time.monotonic() < deadline, result
                time.sleep(0.25)
        finally:
            reset_role(role)
        assert result["status"] == "complete", result
        assert result["validated"] == ["music", "design", "video"]
        assert result["bpm"] == 134
        assert first == video.studio.p["id"] != result["project"]
        assert video.studio.load(result["project"])["clips"]
        (score,) = (tmp_path / "music/renders").glob("*.wav")
        with wave.open(str(score)) as audio:
            assert audio.getnchannels() == 2
            assert audio.getnframes() / audio.getframerate() >= 32 * 60 / 134 - 0.05
        cover = tmp_path / "design/docs" / result["document"] / "preview.png"
        with image.open(cover) as artwork:
            assert artwork.size == (1080, 1080)
            artwork.verify()
        movie = tmp_path / "video/exports" / f"sketch-{result['project']}.mp4"
        streams = json.loads(
            subprocess.check_output(
                ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(movie)]
            )
        )["streams"]
        assert {s["codec_type"] for s in streams} == {"video", "audio"}
        frames = next(s for s in streams if s["codec_type"] == "video")
        assert (frames["width"], frames["height"]) == (1080, 1080)
        assert all(abs(float(s["duration"]) - result["seconds"]) < 0.1 for s in streams)
    assert os.environ["ELY_HOME"] == str(other)
    for folder in ("music", "design", "video"):
        assert not (other / folder).exists()


@pytest.mark.parametrize("relocated", [False, True])
def test_private_sketch_through_will_and_studios(tmp_path, monkeypatch, tmp_path_factory, relocated):
    from ely.kernel.config import Config
    from plugins.will import creative

    image_module = pytest.importorskip("PIL.Image")
    binary = os.environ.get("ELYSIUM_TEST_DAW_BINARY")
    if not binary:
        pytest.skip("Requires ELYSIUM_TEST_DAW_BINARY")
    if relocated:
        library = tmp_path_factory.mktemp("Scores")
        try:
            (tmp_path / "music").symlink_to(library, target_is_directory=True)
        except (NotImplementedError, OSError):
            pytest.skip("Directory symlink support required")
        monkeypatch.setenv("ELY_MUSIC_ROOT", str(library))
    prepare(tmp_path, monkeypatch, "local_web music video design studios will")
    with (tmp_path / "ely.toml").open("a") as f:
        f.write(
            "\n[will]\nenabled=true\nstudy=true\ninitiative=false\ntelegram=false\n"
        )
    cfg = Config.load(tmp_path / "ely.toml")
    monkeypatch.setenv(
        "ELYSIUM_DESKTOP_RENDERER", str(Path(binary).resolve(strict=True))
    )
    with closing(App(cfg)) as app:
        will = app.registry.services["will"]
        studio = app.registry.plugins["studios"].instance
        video = app.registry.plugins["video"].instance
        active = video.studio.p["id"]
        now = will.clock()
        mood = creative.advance({}, now)
        mood.update(hunger=91, energy=84)
        will.mood["creative"] = mood
        monkeypatch.setattr(
            will,
            "_affect_snapshot",
            lambda: {"energy": 0.8, "arousal": 0.5, "valence": 0.6},
        )
        assert creative.private_sketch(will)
        assert not creative.private_sketch(will)
        (status,) = (tmp_path / "studios/sketches").glob("*/status.json")
        folder = status.parent
        deadline = time.monotonic() + 300
        while True:
            result = json.loads(studio.studio_sketch_status(folder.name))
            if result["status"] in ("complete", "failed"):
                break
            assert time.monotonic() < deadline, result
            time.sleep(0.25)
        assert result["status"] == "complete", result
        assert result["validated"] == ["music", "design"]
        assert result["style"] == "pulse" and active == video.studio.p["id"]
        (score,) = (tmp_path / "music/renders").glob("*.wav")
        with wave.open(str(score)) as wav:
            assert (
                wav.getnchannels() == 2 and wav.getnframes() > wav.getframerate() * 14
            )
        with image_module.open(
            tmp_path / "design/docs" / result["document"] / "preview.png"
        ) as image:
            assert image.size == (1080, 1080)
            image.verify()
        assert result["audio"] in {asset["id"] for asset in studio.assets("music")["assets"]}
        facts = app.store.facts_table("will")
        assert len(facts) == 2 and not app.store.facts_table("default")
        assert len(will.mood["creative"]["recent"]) == 2
    with closing(App(cfg)) as app:
        will = app.registry.services["will"]
        assert will.mood["sketch_at"] >= now
        assert not creative.private_sketch(will)
        app.bus.emit(
            "creative.finished",
            hook_timeout=5.0,
            scope="will",
            id=folder.name,
            domain="music",
            status="validated",
            title="Repeated",
        )
        assert len(app.store.facts_table("will")) == 2
        assert len(will.mood["creative"]["recent"]) == 2
