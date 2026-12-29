"""Test worker startup and cancellation without launching models or posting alerts."""

import logging
import threading
from types import SimpleNamespace as NS

import pytest

from modules.diagnostics.watchdog import morning
from modules.diagnostics.watchdog.plugin import WatchdogPlugin


@pytest.fixture
def dog(tmp_path):
    worker = WatchdogPlugin()
    paths = NS(home=tmp_path, scratch=tmp_path / "scratch")
    worker.setup(NS(log=logging.getLogger("test.watchdog"), cfg=NS(paths=paths)))
    worker._model_busy = lambda: False
    worker._mem_available_gb = lambda: 64.0
    worker._notify = lambda text: None
    worker.tests_at = "00:00"
    worker.summary_at = "24:00"
    yield worker
    worker.teardown()


def fail_first(monkeypatch, name):
    real = threading.Thread.start
    attempts = []

    def start(thread):
        if thread.name != name:
            return real(thread)
        attempts.append(thread)
        if len(attempts) == 1:
            raise RuntimeError("simulated thread limit")
        thread.run()

    monkeypatch.setattr(threading.Thread, "start", start)


@pytest.mark.parametrize("summary", [False, True])
def test_morning_can_retry_on_the_same_day(tmp_path, monkeypatch, dog, summary):
    path = tmp_path / "health/morning.json"
    original = {"tests": {"at": 0}, "tests_day": "yesterday"}
    morning.save(path, original)
    if summary:
        dog.summary_at = "00:00"
    job = "summary" if summary else "tests"
    seen = []
    dog._night_tests = lambda path: seen.append("tests")
    dog._send_summary = lambda path, today: seen.append("summary")
    fail_first(monkeypatch, "watchdog-morning")
    dog._morning()
    assert not dog._morning_busy.is_set()
    assert not seen and morning.load(path) == original
    dog._morning()
    dog._morning()
    assert seen == [job] and not dog._morning_busy.is_set()
    assert morning.load(path)[job + "_day"] != "yesterday"


def attach_model(dog, starts):
    models = NS(
        profiles={}, alive=lambda: False, starting=lambda: False, expected_profile=lambda: "fixture",
        model_start=lambda name: starts.append(name) or "ok",
    )
    dog.app = NS(registry=NS(plugins={"models": NS(instance=models)}))
    return models


def test_thread_failure_does_not_spend_a_restart(monkeypatch, dog):
    starts = []
    attach_model(dog, starts)
    fail_first(monkeypatch, "revive-model")
    assert not dog._revive()
    assert not dog._reviving.is_set() and not dog._revives
    assert dog._revive()
    assert starts == ["fixture"] and len(dog._revives) == 1
    assert not dog._revive()


@pytest.mark.parametrize("change", ["stopped", "new_profile", "alive", "busy"])
def test_delayed_restart_rechecks_user_choice(monkeypatch, tmp_path, dog, change):
    from contextlib import nullcontext

    from ely.core.heavy import heavy_job

    starts = []
    models = attach_model(dog, starts)
    queued = []
    monkeypatch.setattr(threading.Thread, "start", lambda thread: queued.append(thread))
    assert dog._revive()
    if change == "stopped":
        dog.teardown()
    elif change == "new_profile":
        models.expected_profile = lambda: "other"
    elif change == "alive":
        models.alive = lambda: True
    else:
        assert change == "busy"
    with heavy_job(tmp_path, "rendering") if change == "busy" else nullcontext():
        queued.pop().run()
    assert not starts and not dog._reviving.is_set()
    assert not dog._revives


def test_shutdown_cancels_unstarted_morning(monkeypatch, tmp_path, dog):
    queued, calls = [], []
    monkeypatch.setattr(threading.Thread, "start", lambda thread: queued.append(thread))
    dog._night_tests = lambda path: calls.append(path)
    dog._morning()
    dog.teardown()
    queued.pop().run()
    assert not calls and not dog._morning_busy.is_set()
    assert not morning.load(tmp_path / "health/morning.json")
    dog._morning()
    assert not queued


def test_invalid_daily_state_is_recoverable(tmp_path):
    path = tmp_path / "morning.json"
    path.write_text("[]", encoding="utf-8")
    assert morning.load(path) == {}


def test_model_cancelled_while_notifying(dog, monkeypatch):
    starts = []
    models = attach_model(dog, starts)
    monkeypatch.setattr(threading.Thread, "start", lambda thread: thread.run())
    dog._notify = lambda text: setattr(models, "expected_profile", lambda: "")
    assert dog._revive()
    assert not starts and not dog._revives and not dog._reviving.is_set()


def test_a_failed_notice_cannot_block_recovery(dog, monkeypatch):
    starts = []
    attach_model(dog, starts)
    monkeypatch.setattr(threading.Thread, "start", lambda thread: thread.run())

    def offline(text):
        raise OSError("simulated transport failure")

    dog._notify = offline
    assert dog._revive()
    assert starts == ["fixture"] and not dog._reviving.is_set()


def test_user_stop_during_last_health_probe(dog, monkeypatch):
    starts = []
    models = attach_model(dog, starts)
    monkeypatch.setattr(threading.Thread, "start", lambda thread: thread.run())

    def stopped():
        models.expected_profile = lambda: ""
        return False

    dog._notify = lambda text: setattr(models, "alive", stopped)
    assert dog._revive()
    assert not starts and not dog._revives and not dog._reviving.is_set()
