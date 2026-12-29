"""Run installed studio plugins against an explicitly relocated music library."""

import json
import os
import shutil
import time
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock

import pytest
from test_workstation_port import prepare

from ely.app import App
from ely.core.scope import reset_scope, set_scope


@pytest.fixture
def library(tmp_path, monkeypatch):
    home = tmp_path / "profile"
    home.mkdir()
    root = tmp_path / "Диск" / "音楽"
    root.mkdir(parents=True)
    try:
        (home / "music").symlink_to(root, target_is_directory=True)
    except (NotImplementedError, OSError):
        pytest.skip("Directory symlink support required")
    monkeypatch.setenv("ELY_MUSIC_ROOT", str(root))
    cfg = prepare(home, monkeypatch, "local_web telegram music video design studios")
    cfg.telegram.admin_chats = ["72"]
    cfg.telegram.attachments = True
    return cfg, root


def test_catalog_and_sample_import(library, monkeypatch):
    cfg, root = library
    with closing(App(cfg)) as app:
        studio = app.registry.plugins["studios"].instance
        renders = root / "renders"
        renders.mkdir(exist_ok=True)
        audio = renders / "bass.wav"
        audio.write_bytes(b"render")
        generated = root / "generations"
        generated.mkdir(exist_ok=True)
        for i, (base, scope) in enumerate(
            ((root, ""), (cfg.paths.home / "music", ""), (root, "tg:7"))
        ):
            path = generated / f"ace{i:020}.flac"
            path.write_bytes(b"master")
            job = {
                "status": "complete",
                "scope": scope,
                "id": path.stem,
                "file": str(base / "generations" / path.name),
            }
            path.with_suffix(".json").write_text(json.dumps(job))
        assets = {row["name"]: row for row in studio.assets("music")["assets"]}
        assert set(assets) == {
            "bass.wav",
            "ace" + "0" * 20 + ".flac",
            f"ace{1:020}.flac",
        }
        key = assets["bass.wav"]["id"]
        result = studio.transfer(key, "music")
        assert (root / "samples" / result["sample"]).read_bytes() == b"render"
        monkeypatch.delenv("ELY_MUSIC_ROOT")
        assert not studio.assets("music")["assets"]
        with pytest.raises(ValueError):
            studio.transfer(key, "music")


def test_owner_delivery(library, monkeypatch):
    cfg, root = library
    with closing(App(cfg)) as app:
        tg = app.registry.channels["telegram"]
        tg.bot.upload = Mock(return_value={"message_id": 77})
        music = app.registry.plugins["music"].instance
        scope = set_scope("telegram:72")
        try:
            music.music_new("Bright", abc="C2 E2 G2 c2 |")
            music.music_midi("export", send=True)
            assert tg.bot.upload.call_count == 1
            method, recipient, _, path, _ = tg.bot.upload.call_args.args
            assert (method, recipient) == ("sendDocument", 72)
            assert path.parent == root / "export" and path.read_bytes().startswith(
                b"MThd"
            )
            assert not tg._sendable(path, "guest", 73, source="music")
            assert not tg._sendable(path, "admin", 72, source="tts")
            assert not tg._sendable(path, "admin", 72)
            monkeypatch.delenv("ELY_MUSIC_ROOT")
            assert not tg._sendable(path, "admin", 72, source="music")
        finally:
            reset_scope(scope)


def test_nested_output_link(library):
    cfg, root = library
    with closing(App(cfg)) as app:
        music = app.registry.plugins["music"].instance
        studio = app.registry.plugins["studios"].instance
        outside = root.parent / "other"
        outside.mkdir()
        (outside / "track.wav").write_bytes(b"unrelated")
        for name in ("renders", "export"):
            (root / name).symlink_to(outside, target_is_directory=True)
        music.music_new("Beat", abc="C2 E2 G2 c2 |")
        assert not studio.assets("music")["assets"]
        assert music.file_bytes("track.wav") is None
        with pytest.raises(ValueError):
            music.music_midi("export")
        assert not list(outside.glob("*.mid"))


def test_video_restart(library, monkeypatch):
    cfg, root = library
    binary = os.getenv("ELYSIUM_TEST_DAW_BINARY")
    if not binary or not all(shutil.which(s) for s in ("ffmpeg", "ffprobe")):
        pytest.skip("Requires a native renderer, FFmpeg and ffprobe")
    monkeypatch.setenv(
        "ELYSIUM_DESKTOP_RENDERER", str(Path(binary).resolve(strict=True))
    )
    with closing(App(cfg)) as app:
        studio = app.registry.plugins["studios"].instance
        video = app.registry.plugins["video"].instance
        timeline, validate, probe, _ = video.sketch_api()

        def fail(*args):
            raise OSError("Export interrupted")

        monkeypatch.setattr(
            video, "sketch_api", lambda: (timeline, validate, probe, fail)
        )
        job = json.loads(
            studio.studio_sketch("Night Bus", style="pulse", seed=19, video=True)
        )["id"]
        deadline = time.monotonic() + 180
        while True:
            state = json.loads(studio.studio_sketch_status(job))
            if state["status"] in ("failed", "complete"):
                break
            assert time.monotonic() < deadline
            time.sleep(0.1)
        assert state["status"] == "failed" and state["stage"] == "video", state
        assert state["validated"] == ["music", "design"]
        assert state["error"] == "Export interrupted"
        assert not list((cfg.paths.home / "video/exports").glob("*.mp4"))
    with closing(App(cfg)) as app:
        studio = app.registry.plugins["studios"].instance
        video = app.registry.plugins["video"].instance.studio
        assert json.loads(studio.studio_sketch_status(job)) == state
        assert state["audio"] in {r["id"] for r in studio.assets("music")["assets"]}
        assert state["cover"] in {r["id"] for r in studio.assets("design")["assets"]}
        video.commit(video.load(state["project"]))
        video.call({"action": "export"})
        deadline = time.monotonic() + 180
        while video.job:
            assert time.monotonic() < deadline
            time.sleep(0.1)
        movies = studio.assets("video")["assets"]
        assert len(movies) == 1, video.status
        sample = studio.transfer(movies[0]["id"], "music")["sample"]
        assert (root / "samples" / sample).read_bytes()[:4] == b"RIFF"
        assert len(list((root / "renders").glob("*.wav"))) == 1


def test_panel_only_reads_approved_samples(library, monkeypatch):
    cfg, root = library
    with closing(App(cfg)) as app:
        music = app.registry.plugins["music"].instance
        path = root / "samples" / "kit" / "drum.wav"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"beat")
        assert music.file_bytes("sample/kit/drum.wav") == (b"beat", "audio/wav")
        monkeypatch.delenv("ELY_MUSIC_ROOT")
        assert music.file_bytes("sample/kit/drum.wav") is None


def test_lost_worker_before_queue_submission(tmp_path):
    from modules.studio.studios.creative import session_status

    path = tmp_path / "status.json"
    path.write_text(json.dumps({"status": "queued", "validated": []}))
    assert json.loads(session_status(path))["status"] == "failed"


def test_retry_pending_score_after_restart(library, monkeypatch):
    """Replay the desktop save request after granting access to a relocated library."""
    from math import inf, nextafter
    from urllib.error import HTTPError

    from test_workstation_port import query

    from ely.workstation import backend

    cfg, root = library
    cfg.webui = {"enabled": True, "port": 0, "role": "admin"}
    with closing(App(cfg)) as app:
        music = app.registry.plugins["music"].instance
        key = music.panel_action({"action": "new", "title": "Practice"})["id"]
    path = root / f"{key}.json"
    original = path.read_bytes()
    draft = json.loads(original)
    draft["updated"] = nextafter(draft["updated"], inf)
    draft["tracks"][0]["name"] = "Arp"
    queue = root / "pending" / path.name
    queue.parent.mkdir(exist_ok=True)
    queue.write_text(json.dumps({"id": key, "piece": draft}), encoding="utf8")

    def retry(env):
        piece = json.loads(queue.read_bytes())["piece"]
        base = "http://127.0.0.1:" + env["ELY_WORKSTATION_PORT"]
        headers = {"Origin": base, "X-Elysium-Key": env["ELY_WORKSTATION_KEY"]}
        return query(base, "/api/music", headers,
                     {"action": "save", "piece": piece, "expect": piece["updated"]})

    monkeypatch.delenv("ELY_MUSIC_ROOT")
    with closing(App(cfg)) as app, backend(app) as env:
        with pytest.raises(HTTPError) as error:
            retry(env)
        assert "Ссылка вместо каталога проекта" in json.load(error.value)["error"]
        assert path.read_bytes() == original and json.loads(queue.read_bytes())["piece"] == draft

    monkeypatch.setenv("ELY_MUSIC_ROOT", str(root))
    with closing(App(cfg)) as app, backend(app) as env:
        result = retry(env)
        assert result["saved"] and result["updated"] > draft["updated"]
        assert retry(env)["conflict"] is True
        assert json.loads(path.read_bytes())["tracks"][0]["name"] == "Arp"
        (backup,) = (root / "history").glob(f"{key}.*.json")
        assert backup.read_bytes() == original
