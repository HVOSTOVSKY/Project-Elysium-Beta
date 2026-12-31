"""Exercise Will's saved state through the panel, owner commands and scheduler."""

import json
import logging
from datetime import datetime
from types import SimpleNamespace

import pytest

from ely.kernel.bus import Event
from plugins.will.plugin import WillPlugin


def open_will(home):
    will = WillPlugin()
    cfg = SimpleNamespace(paths=SimpleNamespace(home=home), will={"enabled": True, "telegram": True})
    will.setup(SimpleNamespace(cfg=cfg, log=logging.getLogger("will-state")))
    will.clock = lambda: datetime(2026, 12, 29, 12).timestamp()
    will.owner_scopes = lambda: ["web:local"]
    return will


def command(will, text):
    event = Event("turn.start", {
        "scope": "web:local", "session": "web-local", "role": "admin", "text": text,
    })
    will.heard(event)
    assert event.cancelled


def step(will, state):
    # Keep the real scheduler and persistence, with no network or background work.
    will.look = lambda now: {
        "panel": False, "owner": 0, "game": 0, "state": state, "visible": False, "playing": True,
    }
    will._notice_habits = lambda: None
    will._at_table = lambda: False
    will.may_check_health = lambda now: False
    will.tick(will.clock())


def test_busy_time_does_not_accumulate_negative_boredom(tmp_path):
    will = open_will(tmp_path)
    for _ in range(4):
        step(will, "busy")
    assert will.panel()["drives"]["скука"] == 0
    will.teardown()
    resumed = open_will(tmp_path)
    step(resumed, "idle")
    assert resumed.panel()["drives"]["скука"] == 1
    resumed.teardown()


@pytest.mark.parametrize("damage", [
    {"social": None}, {"social": float("nan")}, {"social": True},
    {"boredom": -500}, {"social": 10**350}, {"boredom": 125},
    {"log": None}, {"log": {"at": 50}}, {"curiosity": "high"},
])
def test_partial_damage_keeps_quiet_command_and_other_drives(tmp_path, damage):
    path = tmp_path / "will.json"
    path.write_text(json.dumps({"curiosity": 72, "studies": 2, **damage}), encoding="utf-8")
    will = open_will(tmp_path)
    if "social" in damage:
        assert will.mood["social"] == 20
    command(will, "Элиза, не отвлекай")
    expected = datetime(2026, 12, 30, 10).timestamp()
    assert will.mood["hush_until"] == expected
    assert will.mood["studies"] == 2
    assert will.mood["curiosity"] == (30 if "curiosity" in damage else 72)
    assert will.panel()["hush"]
    cold = open_will(tmp_path)
    assert cold.mood["hush_until"] == expected
    assert len(cold.panel()["log"]) == 1
    command(cold, "Элиза, можешь говорить")
    assert not cold.panel()["hush"]
    cold.teardown()


@pytest.mark.parametrize(("old", "bounded"), [(-500, 0), (120, 100), (17.25, 17.25)])
def test_loaded_drive_is_bounded_before_first_tick(tmp_path, old, bounded):
    (tmp_path / "will.json").write_text(json.dumps({"boredom": old}), encoding="utf-8")
    will = open_will(tmp_path)
    assert will.mood["boredom"] == bounded
    will.teardown()


@pytest.mark.parametrize("patch", [
    {"at": 10**350}, {"hunger": 10**350}, {"energy": float("nan")},
    {"interests": {"design": 10**350, "music": 61}},
])
def test_one_bad_creative_value_keeps_other_interests_and_decisions(tmp_path, patch):
    now = datetime(2026, 12, 29, 12).timestamp()
    done = {"at": now - 1, "id": "one", "domain": "music", "status": "validated", "title": "Rain"}
    creative = {
        "at": now, "interests": {"music": 61},
        "recent": [done, {**done, "domain": []}, {**done, "at": float("nan")},
                   {**done, "at": 10**350}, {**done, "at": True}],
        **patch,
    }
    path = tmp_path / "will.json"
    path.write_text(json.dumps({"creative": creative, "hush_until": now + 120}), encoding="utf-8")
    will = open_will(tmp_path)
    state = will.panel()["creative"]
    assert state["recent"] == [done]
    assert state["interests"]["music"] == 61
    assert state["at"] == now
    assert (state["energy"], state["hunger"]) == (75, 22)
    step(will, "idle")
    saved = json.loads(path.read_bytes())
    assert saved["creative"] == state
    assert saved["hush_until"] == now + 120
    will.teardown()


@pytest.mark.parametrize("hush", [None, "later", True, float("nan"), 10**350])
def test_unreadable_pause_does_not_enable_unsolicited_messages(tmp_path, monkeypatch, hush):
    from plugins.will import plugin

    now = datetime(2026, 12, 29, 12).timestamp()
    monkeypatch.setattr(plugin, "time", SimpleNamespace(time=lambda: now))
    (tmp_path / "will.json").write_text(json.dumps({"hush_until": hush}), encoding="utf-8")
    will = open_will(tmp_path)
    will._thread = SimpleNamespace(is_alive=lambda: True)
    assert will.panel()["hush"]
    assert not will.telegram_initiatives_enabled()
    assert will.mood["hush_until"] == datetime(2026, 12, 30, 10).timestamp()
    command(will, "Элиза, можешь говорить")
    assert will.telegram_initiatives_enabled()
    will.teardown()
    assert not open_will(tmp_path).panel()["hush"]


def test_quiet_time_and_daily_budgets_survive_mixed_saved_values(tmp_path):
    now = datetime(2026, 12, 29, 12).timestamp()
    data = {
        "hush_until": str(now + 90), "opener_at": "123.5", "study_at": None,
        "day": "2026-12-29", "openers": "2", "studies": "invalid", "draws": -1,
        "game_talks": [], "art_draws": False, "gm_topic": 4, "study_turn": "11",
    }
    path = tmp_path / "will.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    will = open_will(tmp_path)
    assert will.panel()["hush"]
    assert will.mood["hush_until"] == now + 90
    assert will.mood["opener_at"] == 123.5
    assert will.mood["openers"] == 2
    assert will.mood["studies"] == 3
    assert will.mood["draws"] == 3
    assert will.mood["game_talks"] == 2
    assert will.mood["art_draws"] == 3
    assert (will.mood["gm_topic"], will.mood["study_turn"]) == (4, 11)
    step(will, "idle")
    assert open_will(tmp_path).mood == will.mood
    will.clock = lambda: datetime(2026, 12, 30, 11).timestamp()
    step(will, "idle")
    assert not will.panel()["hush"]
    for key in ("studies", "draws", "game_talks", "art_draws", "openers"):
        assert will.mood[key] == 0
    will.teardown()


def test_partial_history_keeps_material_for_tonight_and_owner_request(tmp_path):
    from ely.core.store import Store
    from plugins.will.diary import material

    now = datetime(2026, 12, 29, 12).timestamp()
    good_note = {"at": now, "text": "The cello stayed in the mix"}
    decision = {"at": now, "what": "Keep the take", "why": "Clear attack"}
    draft = {
        "log": [[], {"at": now}, decision, {**decision, "at": []}],
        "notes": [good_note, {"at": now, "text": None}, 13, {**good_note, "at": "yesterday"}],
        "health_seen": {"ok": "2026-12-27", "bad": "2026-11-31", "missing": []},
        "covers": {"A": "art.png", "B": ["broken"]},
    }
    path = tmp_path / "will.json"
    path.write_text(json.dumps(draft), encoding="utf-8")
    original = path.read_bytes()
    will = open_will(tmp_path)
    assert path.read_bytes() == original
    command(will, "Элиза, не отвлекай")
    store = Store(tmp_path / "local.db")
    try:
        text = material(store, will.mood, "2026-12-29", ["web:local"])
        assert good_note["text"] in text and decision["what"] in text
    finally:
        store.db.close()
        will.teardown()
    saved = json.loads(path.read_bytes())
    assert saved["notes"] == [good_note]
    assert len(saved["log"]) == 2 and saved["log"][0] == decision
    assert saved["health_seen"] == {"ok": "2026-12-27"}
    assert saved["covers"] == {"A": "art.png"}


@pytest.mark.parametrize("broken", [b'{"log":', b"null", b"[]", b"\xff", b"[" * 4500 + b"]" * 4500])
def test_unreadable_file_is_preserved_before_the_first_save(tmp_path, broken):
    path = tmp_path / "will.json"
    path.write_bytes(broken)
    will = open_will(tmp_path)
    assert path.read_bytes() == broken
    assert will.mood["hush_until"] > 0
    command(will, "Элиза, не отвлекай")
    will.teardown()
    assert [p.read_bytes() for p in tmp_path.glob("will.broken-*")] == [broken]
    cold = open_will(tmp_path)
    assert cold.mood["hush_until"] == datetime(2026, 12, 30, 10).timestamp()
    assert cold.panel()["hush"]
    cold.teardown()
    assert len(list(tmp_path.glob("will.broken-*"))) == 1


def test_repaired_file_is_not_replaced_by_fallback_state(tmp_path):
    path = tmp_path / "will.json"
    path.write_bytes(b"{")
    will = open_will(tmp_path)
    restored = b'{"curiosity": 69, "hush_until": 1234}'
    path.write_bytes(restored)
    will.teardown()
    assert path.read_bytes() == restored


def test_temporary_read_failure_never_overwrites_unseen_state(tmp_path, monkeypatch):
    from pathlib import Path

    path = tmp_path / "will.json"
    saved = b'{"curiosity": 61, "studies": 2}'
    path.write_bytes(saved)
    real = Path.open

    def offline(self, *args, **kwargs):
        if self == path:
            raise PermissionError("offline")
        return real(self, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", offline)
        will = open_will(tmp_path)
    will.teardown()
    assert path.read_bytes() == saved
    assert not list(tmp_path.glob("will.broken-*"))
    assert open_will(tmp_path).mood["curiosity"] == 61


@pytest.mark.parametrize("restore", [True, False])
def test_failed_replacement_rechecks_original_and_keeps_one_backup(tmp_path, monkeypatch, restore):
    from plugins.will import plugin

    path = tmp_path / "will.json"
    damaged = b'{"notes":['
    path.write_bytes(damaged)
    will = open_will(tmp_path)

    def fail(*args, **kwargs):
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(plugin, "atomic_write", fail)
        command(will, "Элиза, не отвлекай")
    assert path.read_bytes() == damaged
    fixed = b'{"curiosity": 77}'
    if restore:
        path.write_bytes(fixed)
    will.teardown()
    assert [p.read_bytes() for p in tmp_path.glob("will.broken-*")] == [damaged]
    if restore:
        assert path.read_bytes() == fixed
    else:
        assert open_will(tmp_path).panel()["hush"]
