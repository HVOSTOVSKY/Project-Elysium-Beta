"""Slow SQLite writers must never cause a second charge or a phantom turn."""

import json
import sqlite3
import time
from contextlib import closing

import pytest
from test_campaign_employment import opened, restore, view
from test_work_commute import web

from ely.i18n import pack


def timeout(db):
    return db.execute("PRAGMA busy_timeout").fetchone()[0]


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_busy_turn_can_be_reopened_once(tmp_path, monkeypatch, lang):
    restore(tmp_path, [])
    with (
        opened(tmp_path, lang) as gm,
        closing(sqlite3.connect(tmp_path / "game.db")) as writer,
    ):
        monkeypatch.setattr(gm.db, "RETRY_DELAYS", ())
        api = web(gm)
        before = gm._read("bay")
        request = {
            "action": "wait",
            "party": "bay",
            "minutes": 2,
            "revision": before["turn"],
        }
        writer.execute("BEGIN IMMEDIATE")
        started = time.monotonic()
        with pytest.raises(ValueError) as caught:
            api.game_act(request)
        assert time.monotonic() - started < 3
        assert str(caught.value) == pack(lang)["game"]["save_busy"]
        assert timeout(gm.db) == 5000 and not gm.db.in_transaction
        assert gm._read("bay") == before
        writer.rollback()
        revision = api.game_act(request)["revision"]
        assert revision == before["turn"] + 1
        with pytest.raises(ValueError, match="stale"):
            api.game_act(request)
    with opened(tmp_path, lang) as reopened:
        assert view(reopened)["revision"] == revision
        assert view(reopened)["minute"] == before["minute"] + 2


@pytest.mark.parametrize("op", ["ticket", "undo", "tool", "sheet", "create"])
def test_busy_writes_preserve_wallet_and_undo(tmp_path, monkeypatch, op):
    restore(tmp_path, [])
    with (
        opened(tmp_path) as gm,
        closing(sqlite3.connect(tmp_path / "game.db")) as writer,
    ):
        gm.db.execute("PRAGMA busy_timeout=10")
        monkeypatch.setattr(gm.db, "RETRY_DELAYS", ())
        api = web(gm)
        gm.panel_action("bay", view(gm)["revision"], "mirror", {"on": False})
        before = gm._read("bay")
        turn = before["turn"]
        offer = api.game_state("bay", "Iris")["leisure"]
        writer.execute("BEGIN IMMEDIATE")
        if op == "ticket":
            req = {
                "action": "leisure",
                "party": "bay",
                "hero": "Iris",
                "operation": "lottery",
                "tag": offer["tag"],
                "amount": 3,
                "revision": turn,
            }
            with pytest.raises(ValueError) as caught:
                api.game_act(req)
            assert str(caught.value) == pack("en")["game"]["save_busy"]
        elif op == "undo":
            with pytest.raises(ValueError, match="save_busy"):
                gm.rewind("bay", turn)
        else:
            result = {
                "tool": lambda: gm.gm_act("bay", "wait 2m", turn),
                "sheet": lambda: gm.gm_enemy("bay", "Moth"),
                "create": lambda: gm.gm_create("new", "Pier", "Find a boat", "Leo"),
            }[op]()
            assert json.loads(result)["error"] == "save_busy"
        assert not gm.db.in_transaction and timeout(gm.db) == 10
        writer.rollback()
        assert gm._read("bay") == before and not gm._read("new")
        assert gm.can_undo("bay", turn) and not gm.can_undo("bay", turn + 1)
        gm.rewind("bay", turn)
        assert view(gm)["revision"] == turn + 1


def test_narration_lock_keeps_the_completed_action(tmp_path, monkeypatch):
    restore(tmp_path, [])
    with (
        opened(tmp_path) as gm,
        closing(sqlite3.connect(tmp_path / "game.db")) as writer,
    ):
        gm.db.execute("PRAGMA busy_timeout=10")
        monkeypatch.setattr(gm.db, "RETRY_DELAYS", ())
        rev = view(gm)["revision"]

        attempts = []
        def scene(*_, expected, expected_world):
            assert expected_world == gm._read_snapshot("bay")[0]
            assert expected == rev + 1
            if not attempts:
                writer.execute("BEGIN IMMEDIATE")
            attempts.append(expected)
            return json.dumps({"revision": rev + 1, "narration": "A ferry arrives."})

        monkeypatch.setattr(gm, "_narrate", scene)
        result = json.loads(gm._resolve_turn("bay", "wait 2m", rev, player_text="Wait"))
        assert result["revision"] == rev + 1 and result["scene_retry"]
        assert result["narration_error"] == "scene_busy" and not result.get("narration")
        assert not gm.db.in_transaction
        writer.rollback()
        assert json.loads(gm.gm_act("bay", "wait 2m", rev))["error"] == "stale"
        retry = json.loads(gm.retry_narration("bay", rev + 1))
        assert retry["revision"] == rev + 1 and not retry.get("scene_retry")
        assert retry["narration"] == "A ferry arrives."
        assert retry["minute"] == result["minute"]
        assert attempts == [rev + 1, rev + 1]
        assert json.loads(gm.retry_narration("bay", rev + 1))["error"] == "stale"


def test_writer_releases_during_first_attempt(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    restore(tmp_path, [])
    with (
        opened(tmp_path) as gm,
        closing(sqlite3.connect(tmp_path / "game.db")) as writer,
    ):
        seen = Event()
        updates = []

        def trace(sql):
            if sql.startswith("UPDATE gm_campaign"):
                updates.append(True)
                seen.set()

        gm.db._conn.set_trace_callback(trace)
        before = view(gm)
        writer.execute("BEGIN IMMEDIATE")
        with ThreadPoolExecutor(1) as pool:
            pending = pool.submit(gm.gm_act, "bay", "wait 2m", before["revision"])
            try:
                assert seen.wait(3)
            finally:
                writer.rollback()
            result = json.loads(pending.result(timeout=4))
        assert result["revision"] == before["revision"] + 1
        assert len(updates) == 1 and timeout(gm.db) == 5000


def test_sql_errors_are_not_reported_as_a_busy_save(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        gm.db.execute("DROP TABLE gm_campaign")
        gm.db.commit()
        with pytest.raises(sqlite3.OperationalError, match="no such table"):
            gm.gm_act("bay", "wait 2m", 0)
        assert timeout(gm.db) == 5000 and not gm.db.in_transaction


def test_failed_commit_does_not_leave_an_undo_or_wallet_change(tmp_path, monkeypatch):
    restore(tmp_path, [])
    with (
        opened(tmp_path) as gm,
        closing(sqlite3.connect(tmp_path / "game.db")) as reader,
    ):
        assert gm.db.execute("PRAGMA journal_mode=DELETE").fetchone()[0] == "delete"
        monkeypatch.setattr(gm.db, "RETRY_DELAYS", ())
        gm.db.execute("PRAGMA busy_timeout=10")
        before = gm._read("bay")
        reader.execute("BEGIN")
        reader.execute("SELECT world FROM gm_campaign").fetchall()
        with pytest.raises(ValueError, match="save_busy"):
            gm.panel_action(
                "bay", before["turn"], "records", {"text": "lottery Iris: 3"}
            )
        reader.rollback()
        assert not gm.db.in_transaction and gm._read("bay") == before
        assert not gm.can_undo("bay", before["turn"] + 1)
        result = gm.panel_action(
            "bay", before["turn"], "records", {"text": "lottery Iris: 3"}
        )
        assert result["revision"] == before["turn"] + 1


def test_busy_mode_change_cannot_report_success(tmp_path, monkeypatch):
    restore(tmp_path, [])
    with opened(tmp_path) as gm, closing(sqlite3.connect(tmp_path / "game.db")) as writer:
        gm.db.execute("PRAGMA busy_timeout=10")
        monkeypatch.setattr(gm.db, "RETRY_DELAYS", ())
        before = gm._read("bay")
        writer.execute("BEGIN IMMEDIATE")
        with pytest.raises(ValueError, match="save_busy"):
            gm.set_narration("bay", before["turn"], True)
        writer.rollback()
        assert gm._read("bay") == before
        result = gm.set_narration("bay", before["turn"], True)
        assert result["revision"] == before["turn"] + 1
        assert gm._read("bay")["play_mode"] == "narrated"


def test_mode_change_checks_for_intervening_writes(tmp_path, monkeypatch):
    restore(tmp_path, [])
    with opened(tmp_path) as gm, opened(tmp_path) as other:
        before = gm._read("bay")
        save_mode = gm._mode

        def interleave(*args, **kwargs):
            other.panel_action("bay", before["turn"], "mirror", {"on": True})
            return save_mode(*args, **kwargs)

        monkeypatch.setattr(gm, "_mode", interleave)
        with pytest.raises(ValueError, match="stale"):
            gm.set_narration("bay", before["turn"], True)
        after = gm._read("bay")
        assert after["turn"] == before["turn"] + 1 and after["mirror_tg"]
        assert after.get("play_mode") == before.get("play_mode")
