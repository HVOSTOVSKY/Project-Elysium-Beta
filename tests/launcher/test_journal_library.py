"""Journal identity and totals across Steam and local installations."""

import json
import sqlite3
import time
from contextlib import closing
from types import SimpleNamespace

import fakegames
import pytest

from gamesmith import cards, library, libscan, sessions, suggest
from plugins.gamesmith.plugin import GameSmith


def local(tmp_path, name):
    root = fakegames.rpgm_mv(str(tmp_path / name / "Same"), title="Same")
    libscan.add_game(root)
    return library.load()["games"][root]["detect"]


def finished(game, duration, count=1):
    end = time.time()
    with closing(sessions._database()) as db, db:
        db.executemany(
            "INSERT INTO sessions(root,name,engine,started,finished,state) VALUES(?,?,?,?,?,'ended')",
            [(game["root"], game["name"], game["engine"], end - duration, end)] * count,
        )


def test_cards_keep_notes_for_same_title_in_separate_folders(tmp_path):
    a, b = local(tmp_path, "One"), local(tmp_path, "Two")
    assert a["name"] == b["name"]
    sessions.add_note(a, "First door")
    sessions.add_note(b, "Second door")
    summaries = {row["key"]: row for row in cards.cards()}
    for game, expected in ((a, "First door"), (b, "Second door")):
        row = summaries[game["root"]]
        assert row["notes"] == 1 and row["last_note"] == expected
    assert all("root" not in row for row in sessions.notes())


def test_suggestions_keep_folder_identity_without_exposing_paths(tmp_path):
    a, b = local(tmp_path, "One"), local(tmp_path, "Two")
    finished(a, 600)
    finished(b, 1200)
    sessions.add_note(b, "Blue gate")
    rows = {r["usual_minutes"]: r for r in suggest.from_library()}
    assert rows[10]["last_note"] == ""
    assert rows[20]["last_note"] == "Blue gate" and rows[20]["kind"] == "continue"
    assert str(tmp_path) not in json.dumps(rows)
    assert all(
        not row["last_note"]
        for row in suggest.suggest(
            [a, b], [], [{"name": a["name"], "text": "Ambiguous"}]
        )
    )


def test_large_library_counts_every_finished_session_and_note(tmp_path):
    a, b = local(tmp_path, "One"), local(tmp_path, "Two")
    finished(a, 600, 2)
    sessions.add_note(a, "Old chapter")
    finished(b, 120, 103)
    with closing(sessions._database()) as db, db:
        db.executemany(
            "INSERT INTO progress(root,name,created,text) VALUES(?,?,?,?)",
            [(b["root"], b["name"], time.time(), str(i)) for i in range(104)],
        )
    assert len(sessions.history(500)) == len(sessions.notes(500)) == 100
    rows = {row["key"]: row for row in cards.cards()}
    assert rows[a["root"]]["minutes"] == 20
    assert rows[a["root"]]["last_note"] == "Old chapter"
    assert rows[b["root"]]["minutes"] == 206
    assert rows[b["root"]]["notes"] == 104 and rows[b["root"]]["last_note"] == "103"
    assert {r["usual_minutes"] for r in suggest.from_library()} == {2, 10}


@pytest.fixture
def pair(tmp_path, monkeypatch):
    home = tmp_path / "Profile 家"
    steam = tmp_path / "Steam"
    apps = steam / "steamapps"
    root = fakegames.rpgm_mv(str(apps / "common" / "App"), title="Same")
    (apps / "appmanifest_42.acf").write_text(
        '"appid" "42"\n"name" "Same"\n"installdir" "App"'
    )
    (steam / "steam.sh").touch()
    proton = apps / "common" / "Proton" / "proton"
    proton.parent.mkdir()
    proton.touch(mode=0o700)
    monkeypatch.setenv("GAMESMITH_STEAM_ROOT", str(steam))
    monkeypatch.setenv("GAMESMITH_HOME", str(home / "gamesmith"))
    monkeypatch.setenv("GAMESMITH_ELYSIUM_HOME", str(home))
    cfg = SimpleNamespace(
        paths=SimpleNamespace(home=home),
        raw_sections={"gamesmith": {"root": str(steam)}},
    )
    compact = GameSmith()
    compact.setup(SimpleNamespace(cfg=cfg))
    libscan.rescan()
    try:
        yield compact, library.load()["games"][root]["detect"]
    finally:
        compact.teardown()


def test_compact_and_launcher_share_steam_journal(pair, tmp_path):
    compact, game = pair
    local_copy = local(tmp_path, "Other")
    sessions.add_note(local_copy, "Unrelated")
    compact.control("note", "steam:42", "Door")
    assert sessions.notes(root=game["root"])[0]["text"] == "Door"
    sessions.add_note(game, "New chapter")
    assert [r["text"] for r in compact.detail("steam:42")["notes"]] == [
        "New chapter",
        "Door",
    ]
    assert [r["text"] for r in compact.recent("steam:42", 12, notes=True)] == [
        "New chapter",
        "Door",
    ]
    assert compact.cards()[0]["notes"] == 2
    assert compact.cards()[0]["last_note"] == "New chapter"
    assert next(row for row in cards.cards() if row["appid"] == "42")["notes"] == 2
    assert [r["text"] for r in sessions.notes(root=local_copy["root"])] == ["Unrelated"]
    assert len(sessions.notes()) == 3
    with closing(sqlite3.connect(compact.database)) as db:
        assert db.execute("SELECT count(*) FROM journal").fetchone()[0] == 1
    with closing(sessions._database()) as db:
        assert db.execute("SELECT count(*) FROM progress").fetchone()[0] == 2


def test_sessions_from_both_clients(pair):
    compact, game = pair
    finished(game, 600)
    with closing(sqlite3.connect(compact.database)) as db, db:
        db.execute("INSERT INTO play VALUES(?,?,'ended',?)", ("steam:42", 120, 420))
    assert [r["duration_seconds"] for r in sessions.history(root=game["root"])] == [
        600,
        300,
    ]
    assert [r["minutes"] for r in compact.detail("steam:42")["sessions"]] == [10, 5]
    assert [r["duration_seconds"] for r in compact.recent("steam:42", 12)] == [600, 300]
    for row in [compact.cards()[0], cards.cards()[0]]:
        assert row["minutes"] == 15 and row["launches"] == 2
    assert suggest.from_library()[0]["usual_minutes"] == 8


def test_another_profile_cannot_supply_notes(pair, tmp_path, monkeypatch):
    compact, game = pair
    compact.control("note", "steam:42", "Private")
    monkeypatch.setenv("GAMESMITH_HOME", str(tmp_path / "Other" / "gamesmith"))
    assert sessions.notes() == []
    assert not cards.cards()


def test_stale_monitor_is_not_an_active_session_in_either_client(pair):
    compact, game = pair
    with closing(sessions._database()) as db, db:
        db.execute(
            "INSERT INTO sessions(root,name,started,state,monitor) VALUES(?,?,1,'running',-1)",
            (game["root"], game["name"]),
        )
    assert not sessions.history(active=True)
    assert not compact.recent("steam:42", 30, active=True)
    assert compact.detail("steam:42")["sessions"] == [
        {"started": 1, "state": "interrupted", "minutes": 0}
    ]
    assert compact.cards()[0]["launches"] == 0


def test_eliza_catalog_counts_both_clients_without_paths(pair):
    compact, game = pair
    finished(game, 610)
    with closing(sqlite3.connect(compact.database)) as db, db:
        db.execute("INSERT INTO play VALUES(?,?,'ended',?)", ("steam:42", 120, 420))
    (row,) = library.catalog()
    assert row["launches"] == 2 and row["last_played"] > 120
    assert game["root"] not in json.dumps(row)


def test_peer_symlink_does_not_disclose_another_journal(pair, tmp_path):
    compact, game = pair
    compact.control("note", "steam:42", "Private")
    other = tmp_path / "peer.db"
    compact.database.replace(other)
    compact.database.symlink_to(other)
    assert not sessions.notes(root=game["root"])
