"""Exercise real storage and the executor with a single busy worker."""

import logging
import threading
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from modules.agent.scheduler.plugin import SchedulerPlugin


@pytest.fixture
def scheduler(tmp_path):
    cfg = SimpleNamespace(paths=SimpleNamespace(home=tmp_path), scheduler={"max_workers": 1})
    plugin = SchedulerPlugin()
    plugin.setup(SimpleNamespace(cfg=cfg, log=logging.getLogger("scheduler")))
    plugin.schedule_add("daily", "* * * * *", "probe", overlap_policy="coalesce")
    try:
        yield plugin
    finally:
        plugin.stop()
        plugin._executor.shutdown(wait=True)


@contextmanager
def occupied(plugin):
    started, release = threading.Event(), threading.Event()

    def block():
        started.set()
        assert release.wait(10)

    worker = plugin._executor.submit(block)
    try:
        assert started.wait(5)
        yield
    finally:
        release.set()
        worker.result(timeout=5)


@pytest.mark.parametrize("action", ["remove", "pause", "pause_resume", "replace", "stop"])
def test_cancel_before_worker_starts(scheduler, action):
    task = scheduler.tasks["daily"]
    calls = []
    scheduler._run_ask = lambda task: calls.append(task.payload) or "ok"
    with occupied(scheduler):
        assert scheduler._submit(task, task.created + 60)
        if action == "stop":
            scheduler.stop()
        elif action in {"remove", "replace"}:
            scheduler.schedule_remove(task.id)
            if action == "replace":
                scheduler.schedule_add(task.id, "* * * * *", "replacement")
        else:
            scheduler.set_enabled(task.id, False)
            if action == "pause_resume":
                scheduler.set_enabled(task.id, True)
    scheduler._executor.shutdown(wait=True)
    assert not calls
    assert task.runs == 0
    assert not scheduler.is_running(task.id)


@pytest.mark.parametrize("manual", [False, True])
def test_overlapping_launch_never_runs_after_pause(scheduler, manual):
    task = scheduler.tasks["daily"]
    began, release = threading.Event(), threading.Event()
    calls = []

    def perform(current):
        calls.append(current.id)
        began.set()
        assert release.wait(10)
        return "done"

    scheduler._run_ask = perform
    try:
        assert scheduler._submit(task, task.created)
        assert began.wait(5)
        if manual:
            assert "поставлена" not in scheduler.run_task(task.id)
        else:
            assert not scheduler._submit(task, task.created + 60)
            scheduler.set_enabled(task.id, False)
    finally:
        release.set()
    scheduler._executor.submit(lambda: None).result(timeout=5)
    scheduler._executor.shutdown(wait=True)
    assert calls == [task.id]
    assert task.last_status == "ок"


def test_executor_rejection_does_not_consume_due_time(scheduler):
    task = scheduler.tasks["daily"]
    before = task.last_run
    scheduler._executor.shutdown(wait=True)
    assert not scheduler._submit(task, task.created + 60)
    assert not scheduler.is_running(task.id)
    assert task.last_run == before
    assert scheduler._store.load()[task.id].last_run == before


@pytest.mark.parametrize("broken_notification", [False, True])
def test_coalescing_keeps_only_latest_tick_even_if_notification_fails(scheduler, broken_notification):
    task = scheduler.tasks["daily"]
    task.chat_id = "42"
    starts = []
    notified = []
    began, release, finished = threading.Event(), threading.Event(), threading.Event()

    def perform(current):
        starts.append(current.last_run)
        if len(starts) == 1:
            began.set()
            assert release.wait(10)
        else:
            finished.set()
        return "done"

    def notify(current, text):
        notified.append(text)
        if broken_notification:
            raise OSError("delivery unavailable")

    scheduler._run_ask = perform
    scheduler._notify = notify
    try:
        assert scheduler._submit(task, task.created)
        assert began.wait(5)
        for offset in (60, 120, 60, 120):
            assert not scheduler._submit(task, task.created + offset)
    finally:
        release.set()
    assert finished.wait(3)
    scheduler._executor.shutdown(wait=True)
    assert starts == [task.created, task.created + 120]
    assert notified == ["done", "done"]
    assert not scheduler.is_running(task.id)
    restored = scheduler._store.load()[task.id]
    assert restored.runs == 2 and restored.last_run == task.created + 120


def test_reusing_a_name_before_worker_starts_isolated_from_cancelled_job(scheduler):
    task = scheduler.tasks["daily"]
    calls = []
    scheduler._run_ask = lambda task: calls.append(task.payload) or "done"
    with occupied(scheduler):
        assert scheduler._submit(task, task.created)
        scheduler.schedule_remove(task.id)
        scheduler.schedule_add(task.id, "* * * * *", "replacement")
        assert "поставлена" in scheduler.run_task(task.id)
    scheduler._executor.shutdown(wait=True)
    assert calls == ["replacement"]
    assert not scheduler.is_running(task.id)


def test_external_edit_drops_queued_work_without_overwriting_schedule(scheduler):
    task = scheduler.tasks["daily"]
    calls = []
    scheduler._run_ask = lambda task: calls.append(task.id) or "done"
    with occupied(scheduler):
        assert scheduler._submit(task, task.created)
        scheduler.path.write_bytes(b"[]")
    scheduler._executor.shutdown(wait=True)
    assert not calls and not scheduler.is_running(task.id)
    assert scheduler.path.read_bytes() == b"[]"


def test_cron_tick_does_not_replay_a_queued_or_finished_minute(scheduler, monkeypatch):
    import time

    task = scheduler.tasks["daily"]
    minute = (int(task.created) // 60 + 1) * 60
    calls = []
    scheduler._run_ask = lambda task: calls.append(task.last_run) or "ok"
    monkeypatch.setattr(time, "time", lambda: minute + 10)
    with occupied(scheduler):
        scheduler.tick()
        scheduler.tick()
        assert not task.runs and not task.last_run
    scheduler._executor.submit(lambda: None).result(timeout=5)
    scheduler.tick()
    scheduler._executor.shutdown(wait=True)
    assert calls == [minute]
    assert scheduler._store.load()[task.id].last_run == minute


@pytest.mark.parametrize("manual", ["foreground", "panel", "tool"])
def test_run_now_keeps_the_recurring_schedule_paused(scheduler, manual):
    task = scheduler.tasks["daily"]
    scheduler.set_enabled(task.id, False)
    scheduler._run_ask = lambda current: "done"
    if manual == "foreground":
        assert scheduler.run_once(task.id) == (True, "done")
    elif manual == "panel":
        assert scheduler.control(task.id, scheduler.task_version(task), "run")
    else:
        assert "поставлена" in scheduler.run_task(task.id)
    scheduler._executor.shutdown(wait=True)
    assert task.runs == 1
    assert not scheduler._store.load()[task.id].enabled


def test_already_stopped_plugin_refuses_foreground_work(scheduler):
    scheduler.stop()
    scheduler._run_ask = lambda task: pytest.fail("work after stop")
    assert not scheduler.run_once("daily")[0]


def test_skip_policy_does_not_replay_overlap_after_queue_drains(scheduler, monkeypatch):
    import time

    scheduler.schedule_add("periodic", "* * * * *", "probe", overlap_policy="skip")
    scheduler.set_enabled("daily", False)
    task = scheduler.tasks["periodic"]
    first = (int(task.created) // 60 + 1) * 60
    calls = []
    scheduler._run_ask = lambda current: calls.append(current.id) or "ok"
    with occupied(scheduler):
        monkeypatch.setattr(time, "time", lambda: first)
        scheduler.tick()
        monkeypatch.setattr(time, "time", lambda: first + 60)
        scheduler.tick()
    scheduler._executor.submit(lambda: None).result(timeout=5)
    scheduler.tick()
    scheduler._executor.shutdown(wait=True)
    assert calls == ["periodic"]
    assert scheduler._store.load()["periodic"].last_run == first + 60


@pytest.mark.parametrize("action", ["remove", "pause"])
def test_unsaved_cancellation_keeps_the_original_launch(scheduler, monkeypatch, action):
    task = scheduler.tasks["daily"]
    calls = []
    scheduler._run_ask = lambda current: calls.append(current.id) or "ok"

    def unavailable(entries):
        raise OSError("disk full")

    with occupied(scheduler), monkeypatch.context() as patch:
        assert scheduler._submit(task, task.created)
        patch.setattr(scheduler._store, "save", unavailable)
        with pytest.raises(OSError, match="disk full"):
            if action == "pause":
                scheduler.set_enabled(task.id, False)
            else:
                scheduler.schedule_remove(task.id)
    scheduler._executor.shutdown(wait=True)
    assert calls == [task.id]
    assert scheduler._store.load()[task.id].enabled
