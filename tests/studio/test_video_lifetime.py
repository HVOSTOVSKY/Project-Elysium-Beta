"""Protect timeline edits across cancellations, plugin reloads and worker failures."""

import sys
import threading
from types import SimpleNamespace

import pytest

from ely.core.creative import CreativeQueue
from modules.studio.video import enhance, generator, studio
from modules.studio.video.plugin import VideoPlugin


def test_teardown_drops_only_its_queued_work(tmp_path, monkeypatch):
    queue = CreativeQueue()
    monkeypatch.setattr(studio, "creative", queue)
    hold = threading.Event()
    started = threading.Event()
    queue.submit("active", "music", "desktop", lambda: (started.set(), hold.wait(5)))
    assert started.wait(2)
    plugin = VideoPlugin()
    plugin.studio = session = studio.Studio(tmp_path)
    queue.submit("other", "video", "desktop", lambda: None, lambda: None)
    monkeypatch.setattr(generator, "generate", lambda *args: None)
    try:
        job = session.call({"action": "generate", "prompt": "fog"})["job"]
        assert queue.position(job) == 2
        plugin.teardown()
        plugin.teardown()
        assert not queue.position(job)
        assert queue.position("other") == 1
        assert not session.job
        with pytest.raises(ValueError):
            session.call({"action": "generate", "prompt": "fog"})
    finally:
        queue.cancel(job, {"desktop"})
        hold.set()


def test_teardown_waits_for_running_job_and_discards_late_scene(tmp_path, monkeypatch):
    plugin = VideoPlugin()
    plugin.studio = session = studio.Studio(tmp_path)
    started = threading.Event()
    exited = threading.Event()
    committed = []

    def late_scene(web, folder, data, cancel, progress):
        started.set()
        cancel.wait(3)
        exited.set()
        return "too-late.mp4"

    monkeypatch.setattr(studio, "creative", CreativeQueue())
    monkeypatch.setattr(generator, "generate", late_scene)
    monkeypatch.setattr(session, "change", lambda *args: None)
    monkeypatch.setattr(session, "commit", committed.append)
    session.call({"action": "generate", "prompt": "fog"})
    assert started.wait(2)
    try:
        plugin.teardown()
        assert exited.is_set() and not session.job
        assert session.status == "Остановлено"
        assert not committed
    finally:
        session.cancel.set()
        exited.wait(2)


def test_cancelled_preview_cannot_start_playback(tmp_path, monkeypatch):
    session = studio.Studio(tmp_path)
    monkeypatch.setattr(studio, "render", lambda p, path, preview, cancel: cancel.set())
    session.run("preview", {})
    assert not session.play and session.preview_key is None
    assert session.status == "Остановлено"


def test_already_cancelled_job_does_not_call_generator(tmp_path, monkeypatch):
    session = studio.Studio(tmp_path)
    session.cancel.set()
    called = []
    monkeypatch.setattr(generator, "generate", lambda *args: called.append(True))
    session.run("generate", {})
    assert not called


def test_progress_error_shuts_down_process(tmp_path):
    marker = tmp_path / "late"
    script = (
        f"import time, pathlib; time.sleep(2.2); pathlib.Path({str(marker)!r}).touch()"
    )

    def broken(message):
        raise RuntimeError("progress sink closed")

    with pytest.raises(RuntimeError, match="sink closed"):
        generator.invoke([sys.executable, "-c", script], threading.Event(), broken)
    assert not marker.exists()


def test_failed_progress_parser_shuts_down_upscaler(tmp_path):
    marker = tmp_path / "late"
    script = (
        "import time, pathlib; print('clip invalid', flush=True); "
        f"time.sleep(1.5); pathlib.Path({str(marker)!r}).touch()"
    )
    with pytest.raises(ValueError):
        enhance.invoke(
            [sys.executable, "-c", script],
            studio.Studio(tmp_path),
            "HD",
            1,
            tmp_path / "log",
        )
    assert not marker.exists()


@pytest.mark.parametrize("section", ["video", "comfyui", "imagegen", "default"])
def test_explicit_and_profile_video_models_without_running_comfy(
    tmp_path, monkeypatch, section
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    binary = tmp_path / "engine"
    binary.touch(mode=0o700)
    cfg = SimpleNamespace(
        paths=SimpleNamespace(home=tmp_path), video={"h3_binary": "~/engine"}
    )

    def disabled(name):
        raise RuntimeError("ComfyUI is off")

    web = SimpleNamespace(ctx=SimpleNamespace(cfg=cfg), plugin_of=disabled)
    root = tmp_path / "art/models"
    if section == "video":
        cfg.video["h3_models"] = "~/art/models"
    elif section == "comfyui":
        cfg.comfyui = {"workdir": "~/art"}
    elif section == "imagegen":
        cfg.imagegen = {"comfy_root": "~/art"}
    else:
        root = tmp_path / "engines/ComfyUI/models"
    for name in generator.FILES.values():
        item = root / name
        item.parent.mkdir(parents=True, exist_ok=True)
        item.write_bytes(b"x")
    data = {"seed": 42, "prompt": "sea"}
    args = generator.command(web, data, tmp_path / "out.mp4")
    assert args[0] == str(binary)
    assert all(str(root / f) in args for f in generator.FILES.values())
    cfg.video["h3_binary"] = str(tmp_path)
    with pytest.raises(ValueError, match="sd-cli"):
        generator.command(web, data, tmp_path / "out.mp4")


def test_agent_export_can_be_stopped_from_panel(tmp_path, monkeypatch):
    from modules.studio.video import render

    plugin = VideoPlugin()
    plugin.studio = session = studio.Studio(tmp_path)
    session.p["clips"] = [{"kind": "video"}]
    started = threading.Event()
    failures = []

    def rec(project, path, preview, cancel):
        started.set()
        if cancel.wait(2):
            raise ValueError("cancelled")

    def export():
        try:
            plugin.video_edit("export")
        except ValueError as exc:
            failures.append(str(exc))

    monkeypatch.setattr(render, "render", rec)
    monkeypatch.setattr(studio, "render", rec)
    thread = threading.Thread(target=export)
    thread.start()
    try:
        assert started.wait(2)
        assert session.job
        session.call({"action": "cancel"})
    finally:
        thread.join(3)
    assert failures == ["cancelled"]
    assert not session.job and session.status == "Остановлено"


def test_late_import_cannot_change_closed_timeline(tmp_path, monkeypatch):
    session = studio.Studio(tmp_path)
    committed = []
    monkeypatch.setattr(session, "commit", committed.append)
    monkeypatch.setattr(session, "change", lambda *args: None)

    def copy_media():
        session.close()
        return tmp_path / "late.mp4"

    with pytest.raises(ValueError):
        session.import_asset(copy_media)
    assert not committed
