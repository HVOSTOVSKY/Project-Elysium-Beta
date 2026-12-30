"""Bound session polling and resource lifetime at the ACE service boundary."""

import json
import logging
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from test_music_ace import generator

from ely.core.creative import CreativeQueue
from ely.core.heavy import holder
from modules.studio.music import ace


def test_pause_releases_queue_and_song_can_fork_after_restart(tmp_path, monkeypatch):
    engine, models, service, transport = generator(tmp_path)
    queue = CreativeQueue()
    monkeypatch.setattr(ace, "creative", queue)
    poll = transport.call
    calls = []
    previews = []
    monkeypatch.setattr(engine, "_early_preview", lambda *args: previews.append(args))

    def transport_call(method, path, *args, **kwargs):
        calls.append(path)
        if path.endswith("/events?since=0"):
            return {"status": "running", "events": [
                {"seq": 1, "event": "metadata", "metadata": {"bpm": 115}},
            ]}
        if path.endswith("/events?since=1"):
            return {"status": "paused", "events": [
                {"seq": 2, "event": "audio", "sample_rate": 48000, "end": 96000},
                {"seq": 3, "event": "abc_final", "text": "K:G\nGABc|"},
            ]}
        if "/events?" in path:
            raise ace.AceError("polled again after pause")
        return poll(method, path, *args, **kwargs)

    transport.call = transport_call
    drained = threading.Event()
    try:
        key = engine.start({"caption": "Night", "duration": 30}, scope="desktop")["id"]
        queue.submit("next", "video", "desktop", drained.set)
        assert drained.wait(8)
        job = engine.get(key)
        assert job["status"] == "paused" and not job["error"]
        assert len(calls) == 3 and not job["file"] and not job["master_url"]
        assert job["session"] == "a" * 32 and job["seconds"] == 2 and job["bpm"] == 115
        assert job["score"] == "K:G\nGABc|"
        assert previews == [(key, job["session"], 48000, 96000)]
        assert service.calls == ["ace-start", "ace-stop"]
        assert len(models.calls) == 2 and models.calls[0].endswith("-stop")
        assert models.calls[1].endswith(f"-start:{models.current}")
        assert not holder(tmp_path)
    finally:
        engine.close()
    resumed, _, _, api = generator(tmp_path)
    try:
        assert resumed.get(key) == job
        child = resumed.retake(key, 1, 45, background=False)
        assert child["status"] == "complete" and child["source"] == key
        assert child["scope"] == job["scope"] and child["id"] != key
        assert api.calls[0][1] == f"/api/sessions/{job['session']}/retake"
        assert resumed.get(key) == job
    finally:
        resumed.close()


@pytest.mark.parametrize("interruption", ["stop", "close"])
def test_cancellation_wins_over_a_late_pause(tmp_path, interruption):
    engine, models, service, transport = generator(tmp_path)

    def call(method, path, *args, **kwargs):
        if method == "POST":
            return {"id": "a" * 32}
        if interruption == "stop":
            engine.stop(next(iter(engine.jobs)))
        else:
            engine.close()
        return {"status": "paused", "events": [
            {"seq": 1, "event": "abc_final", "text": "late"},
        ]}

    transport.call = call
    job = engine.start({"caption": "Night"}, background=False)
    assert job["status"] == "stopped" and not job["score"]
    assert service.calls[-1] == "ace-stop" and models.calls[-1].endswith(f"-start:{models.current}")
    assert not holder(tmp_path)


@pytest.mark.parametrize("failure", [False, True])
def test_stop_timeout_never_replaces_a_saved_song_or_the_generation_error(
    tmp_path, monkeypatch, caplog, failure
):
    engine, models, _, transport = generator(tmp_path, failed=failure)
    engine.service = ace.AceService(tmp_path, logging.getLogger("ace.stop"), Path(sys.executable))
    monkeypatch.setattr(engine, "_early_preview", lambda *args: None)

    def command(args, **kwargs):
        if args[2] == "stop":
            raise subprocess.TimeoutExpired(args, kwargs["timeout"])
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(ace.subprocess, "run", command)
    job = engine.start({"caption": "Night"}, background=False)
    record = json.loads((engine.folder / (job["id"] + ".json")).read_bytes())
    assert record == job
    if failure:
        assert job["status"] == "failed" and "модель сломалась" in job["error"]
    else:
        assert job["status"] == "complete" and not job["error"]
        assert Path(job["file"]).read_bytes() == b"fLaC-test-song"
    assert any(item.name == "ace.stop" and item.levelno >= logging.WARNING for item in caplog.records)
    assert models.calls[-1].endswith(f"-start:{models.current}")


@pytest.mark.skipif(os.name != "posix", reason="Executable shell test fixture")
def test_diagnostic_bytes_cannot_break_a_successful_cli(tmp_path):
    target = tmp_path / "звук"
    target.write_text("#!/bin/sh\nprintf '\\377' >&2\n")
    target.chmod(0o700)
    service = ace.AceService(tmp_path, logging.getLogger("ace.cli"), target)
    service.start()
    service.stop()
