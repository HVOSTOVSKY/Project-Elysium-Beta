"""Recover whole task lists and preserve the last readable generation on disk."""

import json
import logging
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from modules.agent.scheduler.plugin import SchedulerPlugin


@contextmanager
def client(home):
    scheduler = SchedulerPlugin()
    scheduler.setup(
        SimpleNamespace(
            cfg=SimpleNamespace(paths=SimpleNamespace(home=home)),
            log=logging.getLogger("schedule"),
        )
    )
    try:
        yield scheduler
    finally:
        scheduler.stop()


def task(key):
    return {
        "id": key,
        "kind": "ask",
        "payload": "Проверка",
        "schedule": "15 9 * * 5",
        "enabled": False,
        "chat_id": "72",
        "runs": 3,
        "last_run": 123.5,
        "notify": "on_error",
    }


@pytest.mark.parametrize(
    "damage",
    [
        [task("partial"), {"id": "incomplete"}],
        [task("partial"), task("partial")],
        [dict(task("partial"), enabled="false")],
        [dict(task("partial"), last_run="yesterday")],
        [dict(task("partial"), runs=-1)],
        [dict(task("partial"), kind="unknown")],
        {},
    ],
)
def test_complete_restore_preserves_valid_backup(tmp_path, damage):
    path = tmp_path / "schedule.json"
    backup = tmp_path / "schedule.json.bak"
    bad = json.dumps(damage).encode()
    good = json.dumps([task("archive")], indent=4).encode()
    path.write_bytes(bad)
    backup.write_bytes(good)
    with client(tmp_path) as scheduler:
        assert list(scheduler.tasks) == ["archive"]
        assert not scheduler.tasks["archive"].enabled
        assert path.read_bytes() == bad
        scheduler.schedule_add("fresh", "0 8 * * *", "hello")
    assert backup.read_bytes() == good
    assert [p.read_bytes() for p in tmp_path.glob("schedule.json.*.rejected")] == [bad]
    with client(tmp_path) as scheduler:
        assert list(scheduler.tasks) == ["archive", "fresh"]
        for key, value in task("archive").items():
            assert getattr(scheduler.tasks["archive"], key) == value


def test_no_readable_copy_never_becomes_an_empty_schedule(tmp_path):
    main = tmp_path / "schedule.json"
    backup = tmp_path / "schedule.json.bak"
    main.write_bytes(b"[{}")
    backup.write_bytes(b"\xff")
    with client(tmp_path) as scheduler:
        assert not scheduler.tasks
        with pytest.raises(OSError):
            scheduler.schedule_add("draft", "* * * * *", "hold")
        assert not scheduler.tasks
    assert main.read_bytes() == b"[{}" and backup.read_bytes() == b"\xff"


@pytest.mark.parametrize("action", ["remove", "notify", "enable", "add"])
def test_outdated_writer_cannot_erase_an_edit(tmp_path, action):
    path = tmp_path / "schedule.json"
    path.write_text(json.dumps([task("archive")]))
    with client(tmp_path) as first, client(tmp_path) as second:
        first.schedule_add("new", "5 8 * * *", "reminder")
        saved = path.read_bytes()
        old = second.tasks["archive"].to_dict()
        with pytest.raises(OSError):
            if action == "remove":
                second.schedule_remove("archive")
            if action == "notify":
                second.set_notify("archive", "never")
            if action == "enable":
                second.set_enabled("archive", True)
            if action == "add":
                second.schedule_add("more", "5 9 * * *", "draft")
        assert list(second.tasks) == ["archive"]
        assert second.tasks["archive"].to_dict() == old
    assert path.read_bytes() == saved


def test_primary_write_failure_leaves_both_generations_readable(tmp_path, monkeypatch):
    path = tmp_path / "schedule.json"
    original = json.dumps([task("archive")]).encode()
    path.write_bytes(original)
    replace = type(path).replace

    def fail(source, target):
        if target == path:
            raise OSError("disk full")
        return replace(source, target)

    with client(tmp_path) as scheduler:
        monkeypatch.setattr(type(path), "replace", fail)
        with pytest.raises(OSError, match="disk full"):
            scheduler.schedule_add("draft", "5 9 * * *", "draft")
        assert list(scheduler.tasks) == ["archive"]
    assert path.read_bytes() == original
    assert (tmp_path / "schedule.json.bak").read_bytes() == original
    assert not list(tmp_path.glob("*.tmp"))


def test_old_client_does_not_fire_removed_task(tmp_path, monkeypatch):
    path = tmp_path / "schedule.json"
    path.write_text(json.dumps([dict(task("old"), enabled=True, schedule="* * * * *")]))
    with client(tmp_path) as current, client(tmp_path) as previous:
        current.schedule_remove("old")
        calls = []
        monkeypatch.setattr(previous, "_run_ask", lambda task: calls.append(task))
        previous.tick()
        assert not previous.run_once("old")[0]
        assert "поставлена" not in previous.run_task("old")
    assert calls == []
    assert json.loads(path.read_bytes()) == []


def test_backup_changed_during_recovery_is_retained(tmp_path):
    path = tmp_path / "schedule.json"
    path.write_bytes(b"bad")
    backup = tmp_path / "schedule.json.bak"
    backup.write_text(json.dumps([task("first")]))
    with client(tmp_path) as old:
        backup.write_text(json.dumps([task("recovered")]))
        with pytest.raises(OSError):
            old.set_enabled("first", True)
    with client(tmp_path) as new:
        assert list(new.tasks) == ["recovered"]
    assert path.read_bytes() == b"bad"


def test_valid_empty_list_takes_priority_over_old_backup(tmp_path):
    (tmp_path / "schedule.json").write_bytes(b"[]")
    (tmp_path / "schedule.json.bak").write_text(json.dumps([task("removed")]))
    with client(tmp_path) as scheduler:
        assert not scheduler.tasks and not scheduler._store.blocked
        scheduler.schedule_add("new", "* * * * *", "text")
    with client(tmp_path) as scheduler:
        assert list(scheduler.tasks) == ["new"]
