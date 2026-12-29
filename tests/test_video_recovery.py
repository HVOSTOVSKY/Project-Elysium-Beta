"""Recovery and conflict handling in independent video sessions."""

import json
import os

import pytest

from modules.studio.video import studio as video
from modules.studio.video.studio import Studio


@pytest.mark.parametrize("action", ["rename", "undo"])
def test_stale_edit_cannot_overwrite_another_session(tmp_path, action):
    first = Studio(tmp_path)
    key = first.call({"action": "rename", "title": "Take 1"})["id"]
    path = first.projects / (key + ".json")
    stamp = path.stat().st_mtime_ns
    second = Studio(tmp_path)
    second.call({"action": "rename", "title": "Take 2"})
    os.utime(path, ns=(stamp, stamp))
    latest = path.read_bytes()
    assert "Take 2" in first.call({"action": "state"})["projects"][0]["title"]
    assert first.load(key)["title"] == "Take 2"

    with pytest.raises(ValueError, match="изменился"):
        first.call({"action": action, "title": "Stale!"})
    assert path.read_bytes() == latest
    assert first.p["title"] == "Take 1"
    assert len(first.history) == 1
    assert first.call({"action": "open", "id": key})["title"] == "Take 2"
    assert not first.history
    first.call({"action": "rename", "title": "Take 3"})
    assert Studio(tmp_path).p["title"] == "Take 3"
    first.call({"action": "undo"})
    assert Studio(tmp_path).p["title"] == "Take 2"


def test_stale_window_cannot_restore_removed_project(tmp_path):
    session = Studio(tmp_path)
    key = session.call({"action": "rename", "title": "Before"})["id"]
    path = session.projects / (key + ".json")
    path.unlink()
    with pytest.raises(ValueError, match="изменился"):
        session.call({"action": "fade"})
    assert not path.exists()
    assert session.call({"action": "new"})["id"] != key


@pytest.mark.parametrize("damage", ["link", "overflow", "nesting"])
def test_gallery_recovers_from_invalid_neighbor(tmp_path, damage):
    studio = Studio(tmp_path)
    key = studio.call({"action": "rename", "title": "Good"})["id"]
    bad = studio.projects / ("b" * 32 + ".json")
    if damage == "link":
        bad.symlink_to(tmp_path / "gone.json")
    elif damage == "overflow":
        clip = {"kind": "audio", "path": "x.wav", "duration": 10**410}
        bad.write_text(json.dumps({"id": bad.stem, "clips": [clip]}))
    else:
        bad.write_text("[" * 10000 + "]" * 10000)
    (studio.base / "active").write_text(bad.stem)
    reopened = Studio(tmp_path)
    assert [r["id"] for r in reopened.snapshot()["projects"]] == [key]
    assert reopened.call({"action": "open", "id": key})["title"] == "Good"
    reopened.call({"action": "rename", "title": "Recovered"})
    assert Studio(tmp_path).p["title"] == "Recovered"
    assert bad.is_symlink() if damage == "link" else bad.exists()


def test_open_keeps_original_bytes_and_time(tmp_path):
    studio = Studio(tmp_path)
    key = "c" * 32
    file = studio.projects / (key + ".json")
    raw = json.dumps({"id": key, "clips": [], "title": "Legacy"}).encode()
    file.write_bytes(raw)
    stamp = file.stat().st_mtime_ns
    assert studio.call({"action": "open", "id": key})["selected"] == -1
    assert file.read_bytes() == raw and file.stat().st_mtime_ns == stamp
    studio.call({"action": "rename", "title": "New"})
    assert Studio(tmp_path).p["title"] == "New"


def test_last_project_marker_failure_does_not_lose_an_edit(tmp_path, monkeypatch):
    session = Studio(tmp_path)
    active = session.base / "active"
    write = video.atomic_write

    def fail_marker(path, contents):
        if path == active:
            raise OSError("marker unavailable")
        write(path, contents)

    with monkeypatch.context() as patch:
        patch.setattr(video, "atomic_write", fail_marker)
        saved = session.call({"action": "rename", "title": "Saved"})
        assert "автооткрытие" in saved["status"].lower()
        assert not active.exists()
        assert session.load(saved["id"])["title"] == "Saved"
    again = session.call({"action": "rename", "title": "Next"})
    assert "автооткрытие" not in again["status"].lower()
    assert Studio(tmp_path).p["title"] == "Next"
    assert session.call({"action": "undo"})["title"] == "Saved"


def test_failed_project_write_preserves_undo_and_revision(tmp_path, monkeypatch):
    session = Studio(tmp_path)
    session.call({"action": "rename", "title": "First"})

    def fail_write(path, contents):
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(video, "atomic_write", fail_write)
        with pytest.raises(OSError, match="disk full"):
            session.call({"action": "rename", "title": "Lost"})
    assert Studio(tmp_path).p["title"] == session.p["title"] == "First"
    assert len(session.history) == 1
    session.call({"action": "rename", "title": "Retry"})
    assert Studio(tmp_path).p["title"] == "Retry"


def test_invalid_active_link_is_never_followed(tmp_path):
    session = Studio(tmp_path)
    key = session.call({"action": "rename", "title": "Old"})["id"]
    active = session.base / "active"
    outside = tmp_path / "other"
    active.replace(outside)
    active.symlink_to(outside)
    reopened = Studio(tmp_path)
    assert reopened.p["id"] != key
    warning = reopened.call({"action": "rename", "title": "Other"})
    assert "автооткрытие" in warning["status"].lower()
    assert active.is_symlink() and outside.read_text() == key
    assert session.load(key)["title"] == "Old"
