"""Local ACE queue, cancellation and recovery tests without audio generation."""

import json
import logging
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from ely.core.creative import CreativeQueue
from modules.studio.music import ace
from modules.studio.music.plugin import MusicPlugin


def generator(tmp_path):
    return ace.AceGenerator(tmp_path, logging.getLogger("test.ace"), pause=0)


def test_explicit_executable_reuses_existing_install(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    target = tmp_path / "tools with spaces/ace"
    target.parent.mkdir()
    target.touch(mode=0o700)
    service = ace.AceService(tmp_path, None, Path("~/tools with spaces/ace"))
    assert service.binary == target and service.available()


def test_closed_queue_drops_own_requests_across_scopes(tmp_path, monkeypatch):
    queue = CreativeQueue()
    monkeypatch.setattr(ace, "creative", queue)
    gate = threading.Event()
    active = threading.Event()
    queue.submit("block", "video", "", lambda: (active.set(), gate.wait(5)))
    assert active.wait(2)
    queue.submit("other", "music", "desktop", lambda: None, lambda: None)
    plugin = MusicPlugin()
    plugin.ace = engine = generator(tmp_path)
    monkeypatch.setattr(engine, "_run", lambda *a: pytest.fail("retired generator"))
    monkeypatch.setattr(engine, "_run_upload", lambda *a: pytest.fail("retired upload"))
    source = tmp_path / "sample.wav"
    source.write_bytes(b"RIFF")
    ids = []
    try:
        ids.append(engine.start({"caption": "test"}, scope="desktop")["id"])
        ids.append(engine.upload(source, scope="other")["id"])
        plugin.teardown()
        plugin.teardown()
        assert queue.position("other") == 1
        assert not any(queue.position(key) for key in ids)
        assert all(engine.get(key)["status"] == "stopped" for key in ids)
        with pytest.raises(ValueError):
            engine.start({"caption": "late"})
    finally:
        for key in ids:
            queue.cancel(key, {"desktop", "other"})
        gate.set()


def test_stop_while_polling_does_not_consume_late_events(tmp_path):
    engine = generator(tmp_path)
    stopped = []
    polls = []
    engine.service = SimpleNamespace(
        start=lambda: None, stop=lambda: stopped.append(True)
    )

    def call(method, url, *args):
        if method == "POST":
            return {"id": "a" * 32}
        polls.append(url)
        if len(polls) == 1:
            engine.stop(next(iter(engine.jobs)))
            return {
                "status": "running",
                "events": [{"event": "abc_final", "text": "late"}],
            }
        return {"status": "complete"}

    engine.transport = SimpleNamespace(call=call)
    job = engine.start({"caption": "test"}, background=False)
    assert stopped == [True]
    assert job["status"] == "stopped" and not job["score"]
    assert len(polls) == 1
    assert generator(tmp_path).get(job["id"])["status"] == "stopped"


def test_corrupt_and_interrupted_receipts_do_not_break_library(tmp_path):
    engine = generator(tmp_path)
    engine.folder.mkdir(parents=True)
    records = {
        "acegood": {"id": "acegood", "status": "complete", "created": 14},
        "acebad": [],
        "acewrong": {"id": "acegood", "status": "complete"},
        "acetime": {"id": "acetime", "status": "complete", "created": "bad"},
        "acepending": {"id": "acepending", "status": "running", "scope": "local"},
    }
    for key, item in records.items():
        (engine.folder / f"{key}.json").write_text(json.dumps(item))
    jobs = {job["id"]: job for job in engine.list()}
    assert jobs["acegood"] == records["acegood"]
    assert jobs["acebad"]["status"] == jobs["acewrong"]["status"] == "failed"
    assert jobs["acetime"]["created"] == 0
    assert jobs["acepending"]["status"] == "stopped"
    assert engine.get("acepending")["scope"] == "local"
    assert engine.get("acepending")["status"] == "stopped"
    assert (
        json.loads((engine.folder / "acepending.json").read_text())
        == records["acepending"]
    )
