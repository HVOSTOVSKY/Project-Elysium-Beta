"""Exercise library conflicts and session completion."""

import json
import os
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock

import pytest

from gamesmith import library, paths, runners, sessions


def test_cannot_lose_simultaneous_game_and_ui_changes():
    window, assistant = library.load(), library.load()
    library.set_cfg(window, "/games/demo", "width", 1440)
    library.set_cfg(assistant, "/games/demo", "fullscreen", True)
    window["settings"]["animations"] = False
    library.save(window)
    library.save(assistant)
    current = library.load()
    prefs = library.cfg_for(current, "/games/demo")
    assert prefs["width"] == 1440 and prefs["fullscreen"]
    assert not current["settings"]["animations"]
    assert assistant == current


def test_stale_same_key_edit_is_rejected():
    first, second = library.load(), library.load()
    first["defaults"]["width"] = 1920
    second["defaults"]["width"] = 2560
    library.save(first)
    with pytest.raises(OSError):
        library.save(second)
    assert library.load()["defaults"]["width"] == 1920


def test_bad_structure_keeps_healthy_games_and_original():
    library.load()
    path = Path(library.lib_file())
    path.write_text(json.dumps({"games": {"/ok": {"runs": 2}, "/bad": False},
                                "defaults": None, "settings": [], "roots": [False, "/ok"]}))
    value = library.load()
    assert value["roots"] == ["/ok"] and value["settings"]["animations"]
    assert value["games"] == {"/ok": {"runs": 2}}
    assert next(path.parent.glob("library.json.broken*")).read_bytes() == path.read_bytes()


def test_failed_flush_preserves_previous_bytes(tmp_path, monkeypatch):
    path = tmp_path / "preferences"
    path.write_bytes(b"original")
    monkeypatch.setattr(os, "fsync", Mock(side_effect=OSError("disk")))
    with pytest.raises(OSError):
        paths.atomic_write(path, b"replacement")
    assert path.read_bytes() == b"original"
    assert list(tmp_path.iterdir()) == [path]


def test_active_session_and_recent_game_have_sql_indexes():
    with closing(sessions._database()) as db:
        for condition in ("root='demo'", "state IN ('starting', 'running')"):
            plan = db.execute(f"EXPLAIN QUERY PLAN SELECT * FROM sessions WHERE {condition} ORDER BY id DESC")
            assert any("INDEX" in row[3] for row in plan)


@pytest.mark.parametrize("fails", [False, True])
def test_monitor_releases_tracking_and_closes_resources(tmp_path, monkeypatch, fails):
    monkeypatch.setenv("GAMESMITH_ELYSIUM_HOME", str(tmp_path / "absent"))
    proc = Mock(pid=819191)
    monkeypatch.setattr(runners, "start_command", lambda *args: proc)
    wait = Mock(side_effect=RuntimeError("monitor") if fails else None, return_value=(0, "ended"))
    monkeypatch.setattr(sessions, "_wait", wait)
    game = {"root": "/tmp/demo", "name": "Demo"}
    if fails:
        with pytest.raises(RuntimeError):
            sessions.run(game, [], {}, "file", Mock())
    else:
        sessions.run(game, [], {}, "file", Mock())
    wait.assert_called_once()
    assert sessions.history()[0]["state"] == ("interrupted" if fails else "ended")


def test_independent_launches_increment_runs_and_both_roots_survive():
    first, second = library.load(), library.load()
    for lib, root in ((first, "/one"), (second, "/two")):
        lib["roots"].append(root)
        library.mark_played(lib, "/games/demo")
        library.save(lib)
    current = library.load()
    assert current["roots"] == ["/one", "/two"]
    assert current["games"]["/games/demo"]["runs"] == 2
    library.save(second)
    assert library.load() == current


def test_concurrent_delete_is_not_undone_by_unrelated_edit():
    original = library.load()
    library.set_cfg(original, "/one", "width", 1920)
    library.save(original)
    window, agent = library.load(), library.load()
    window["games"].pop("/one")
    library.save(window)
    library.set_cfg(agent, "/two", "width", 1280)
    library.save(agent)
    assert set(library.load()["games"]) == {"/two"}
