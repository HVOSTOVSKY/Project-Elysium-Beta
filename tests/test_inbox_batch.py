"""Validate local file batches and ownership at the chat queue boundary."""

import base64
import threading
import time
from types import SimpleNamespace

import pytest

from modules.communications.local_web import attach
from modules.communications.local_web.plugin import LocalWebPlugin


def upload(data=b"one", name="notes-1.txt"):
    return {"name": name, "data": base64.b64encode(data).decode()}


@pytest.fixture
def panel(tmp_path):
    obj = LocalWebPlugin.__new__(LocalWebPlugin)
    obj.ctx = SimpleNamespace(cfg=SimpleNamespace(paths=SimpleNamespace(scratch=tmp_path)))
    obj._jobs = {}
    obj._jobs_lock = threading.Lock()
    obj.feed = SimpleNamespace(since=lambda _: ([], 0))
    obj.owner_scope = lambda: "default"
    return obj


def test_two_saves_in_same_millisecond_are_independent(panel, monkeypatch):
    monkeypatch.setattr(time, "time", lambda: 1000.001)
    first, = panel.save_attachments([upload()])
    second, = panel.save_attachments([upload(b"two")])
    assert first != second
    assert first.read_bytes() == b"one" and second.read_bytes() == b"two"
    assert first.name.split("-", 3)[-1] == "notes-1.txt"


@pytest.mark.parametrize("bad", [None, "bad", {}, {"data": "%%%"}, {"data": "eA==", "name": []}])
def test_invalid_tail_does_not_leave_files(panel, tmp_path, bad):
    prior, = panel.save_attachments([upload(b"saved", "keep.txt")])
    with pytest.raises(ValueError):
        panel.save_attachments([upload(), bad])
    assert list((tmp_path / "inbox").iterdir()) == [prior]
    assert prior.read_bytes() == b"saved"


def test_enforce_actual_decoded_size(panel, tmp_path, monkeypatch):
    monkeypatch.setattr(attach, "ATTACH_MAX", 4)
    with pytest.raises(ValueError):
        panel.save_attachments([upload(b"12345")])
    assert not list((tmp_path / "inbox").glob("*"))
    saved, = panel.save_attachments([upload(b"1234")])
    assert saved.read_bytes() == b"1234"


def test_inbox_must_not_redirect(panel, tmp_path):
    outside = tmp_path / "private"
    outside.mkdir()
    try:
        (tmp_path / "inbox").symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory links unavailable")
    with pytest.raises(ValueError):
        panel.save_attachments([upload()])
    assert not list(outside.iterdir())


@pytest.mark.parametrize("reason", ["busy", "stop", "thread"])
def test_unaccepted_job_discards_its_new_files_only(panel, monkeypatch, tmp_path, reason):
    save = panel.save_attachments
    prior, = save([upload(b"previous", "keep.txt")])

    def race(files):
        paths = save(files)
        if reason == "busy":
            panel._jobs["other"] = {"state": "running"}
        if reason == "stop":
            panel._stopping = True
        return paths

    def fail(*args):
        raise RuntimeError("thread unavailable")

    monkeypatch.setattr(panel, "save_attachments", race)
    monkeypatch.setattr(threading.Thread, "start", fail)
    with pytest.raises(RuntimeError if reason == "thread" else ValueError):
        panel.chat_send("Review", files=[upload()])
    assert list((tmp_path / "inbox").iterdir()) == [prior]
    assert prior.read_bytes() == b"previous"
    assert set(panel._jobs) == ({"other"} if reason == "busy" else set())


def test_accepted_job_keeps_the_exact_input(panel, monkeypatch):
    received = []
    monkeypatch.setattr(panel, "_run_job", lambda job, text, files, answer: received.extend(files))
    monkeypatch.setattr(threading.Thread, "start", lambda worker: worker.run())
    result = panel.chat_send("", files=[upload()])
    assert panel._jobs[result["job"]]["files"] == ["notes-1.txt"]
    assert len(received) == 1 and received[0].read_bytes() == b"one"


def test_long_unicode_name_keeps_document_extension(panel):
    path, = panel.save_attachments([upload(name="資料" * 60 + ".docx")])
    assert path.name.endswith(".docx") and len(path.name.encode()) <= 255


def test_storage_failure_removes_partial_batch(panel, tmp_path, monkeypatch):
    previous, = panel.save_attachments([upload()])
    original = attach.tempfile.NamedTemporaryFile
    calls = 0

    def run_out_of_space(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("disk full")
        return original(*args, **kwargs)

    monkeypatch.setattr(attach.tempfile, "NamedTemporaryFile", run_out_of_space)
    with pytest.raises(OSError, match="disk full"):
        panel.save_attachments([upload(), upload(b"two")])
    assert list((tmp_path / "inbox").iterdir()) == [previous]
