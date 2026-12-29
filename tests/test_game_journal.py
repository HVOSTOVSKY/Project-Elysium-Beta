"""Play long campaigns from installed modules with separate chat identities."""

import json
from contextlib import closing, contextmanager

import pytest
from test_game_panels import panel as panel
from test_workstation_port import prepare

from ely.app import App
from ely.core.scope import reset_scope, set_scope


@contextmanager
def player(uid):
    token = set_scope(f"telegram:{uid}")
    try:
        yield
    finally:
        reset_scope(token)


def play(gm, key, start, end, prefix):
    for turn in range(start, end + 1):
        moved = gm._resolve_turn(
            key, "look", turn - 1, player_text=f"{prefix} {turn}", narrate=False
        )
        assert json.loads(moved)["revision"] == turn


def journal(gm, key, revision):
    before = revision + 1
    entries = []
    while before:
        page = gm.journal_page(key, before, revision)
        assert page["revision"] == revision
        assert len(page["entries"]) <= 15
        entries.extend(page["entries"])
        assert 0 <= page["before"] < before
        before = page["before"]
    return entries


def test_older_turns_survive_restart_and_stay_with_their_party(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web telegram")
    with closing(App(cfg)) as app:
        gm = app.registry.plugins["gm"].instance
        for uid, key, label in [
            (72, "bay", "Blue"),
            (73, "bay", "Grey"),
            (72, "hill", "Red"),
        ]:
            with player(uid):
                gm.gm_create(key, world="Island", hero="Jo")
                play(gm, key, 1, 65, label)
                assert len(gm._read(key)["history"]) == 60
    with closing(App(cfg)) as app:
        gm = app.registry.plugins["gm"].instance
        for uid, key, label in [
            (72, "bay", "Blue"),
            (73, "bay", "Grey"),
            (72, "hill", "Red"),
        ]:
            with player(uid):
                rows = journal(gm, key, 65)
                assert [e["action"] for e in rows] == [
                    f"{label} {i}" for i in range(65, 0, -1)
                ]
                assert [e["turn"] for e in rows] == list(range(65, 0, -1))
                assert all("resolved" not in e and e["text"] for e in rows)


def test_mini_app_pages_only_the_authenticated_chat(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web telegram")
    cfg.telegram.admin_chats = ["72"]
    with closing(App(cfg)) as app:
        gm = app.registry.plugins["gm"].instance
        web = app.registry.plugins["local_web"].instance
        for uid, label in [(72, "Sky"), (73, "Earth")]:
            with player(uid):
                gm.gm_create("bay", world=label, hero="Jo")
                play(gm, "bay", 1, 17, label)
        params = {
            "party": "bay",
            "before": "3",
            "revision": "17",
            "scope": "telegram:72",
        }
        for uid, label in [(73, "Earth"), (72, "Sky")]:
            auth = {"user": {"id": uid}, "owner": uid == 72}
            status, page = web.telegram_call("GET", "game", auth, params)
            assert status == 200
            assert [x["action"] for x in page["entries"]] == [
                label + " 2",
                label + " 1",
            ]
            assert page["before"] == 0
            for field in ("before", "revision"):
                for value in ["", "-1", "1.2", "0x1", "3" * 100]:
                    data = params | {field: value}
                    assert web.telegram_call("GET", "game", auth, data)[0] == 400
            assert web.telegram_call("GET", "game", auth, params | {"revision": "15"})[
                1
            ] == {"error": "stale"}
        assert json.loads(gm.gm_state("bay")) == {"error": "missing"}


def test_notes_hidden_rewrite_and_removal(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web")
    with closing(App(cfg)) as app:
        gm = app.registry.plugins["gm"].instance
        gm.gm_create("bay", world="Old city", hero="Jo")
        assert json.loads(gm.gm_note("bay", "Invisible note"))["revision"] == 1
        gm.gm_title("bay", "Glass")
        gm._resolve_turn("bay", "look", 2, player_text="gm_note", narrate=False)
        play(gm, "bay", 4, 64, "Walk")
        rows = journal(gm, "bay", 64)
        assert len(rows) == 63
        assert rows[-1]["caption"] and "Glass" in rows[-1]["text"]
        assert rows[-2]["action"] == "gm_note" and "caption" not in rows[-2]
        assert "Invisible note" not in str(rows)
        gm.rewind("bay", 64, steps=5)
        assert gm.journal_page("bay", 20, 64) == {"error": "stale"}
        assert [x["turn"] for x in journal(gm, "bay", 65)] == list(range(59, 1, -1))
        play(gm, "bay", 66, 72, "Fly")
        gm.rewind("bay", 72, "look", steps=3)
        rows = journal(gm, "bay", 73)
        assert [x["turn"] for x in rows] == [73, 69, 68, 67, 66, *range(59, 1, -1)]
        assert rows[0]["action"] == "look"
        gm.db.execute(
            "DELETE FROM gm_campaign WHERE scope='default' AND campaign='bay'"
        )
        assert not gm.db.execute("SELECT 1 FROM gm_journal").fetchone()
        gm.gm_create("bay", world="New city", hero="Jo")
        assert journal(gm, "bay", 0) == []


def test_desktop_history_uses_explicit_reference(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web telegram")
    cfg.telegram.admin_chats = ["72"]
    with closing(App(cfg)) as app:
        from plugins.local_web.routes import get_routes

        gm = app.registry.plugins["gm"].instance
        web = app.registry.plugins["local_web"].instance
        gm.gm_create("bay", world="Old city", hero="Jo")
        play(gm, "bay", 1, 3, "Local")
        with player(72):
            gm.gm_create("bay", world="Station", hero="Jo")
            play(gm, "bay", 1, 3, "Mobile")
        catalog = get_routes(web, {})["/api/game/parties"]()["parties"]
        (link,) = (item["key"] for item in catalog if item["key"] != "bay")

        def history(key):
            params = {"party": [key], "before": ["3"], "revision": ["3"]}
            return get_routes(web, params)["/api/game/history"]()

        assert history("bay")["entries"][0]["action"] == "Local 2"
        assert history(link)["entries"][0]["action"] == "Mobile 2"
        cfg.telegram.admin_chats = ["73"]
        with pytest.raises(ValueError):
            history(link)


def test_upgrade_and_failed_archive_are_atomic(tmp_path, monkeypatch):
    import sqlite3

    cfg = prepare(tmp_path, monkeypatch, "gm")
    with closing(App(cfg)) as app:
        gm = app.registry.plugins["gm"].instance
        gm.gm_create("bay", world="Island", hero="Jo")
        play(gm, "bay", 1, 60, "Sail")
        gm.db.execute("DROP TRIGGER gm_clear_journal")
        gm.db.execute("DROP TABLE gm_journal")
    with closing(App(cfg)) as app:
        gm = app.registry.plugins["gm"].instance
        gm.db.execute("""CREATE TRIGGER gm_fail_archive BEFORE INSERT ON gm_journal
                      BEGIN SELECT RAISE(ABORT,'full volume'); END""")
        with pytest.raises(sqlite3.IntegrityError, match="full volume"):
            gm.gm_title("bay", "New title")
        assert gm._read("bay")["turn"] == 60
        assert not gm.can_undo("bay", 61)
        assert not gm.journal_archived("bay")
        gm.db.execute("DROP TRIGGER gm_fail_archive")
        assert json.loads(gm.gm_title("bay", "New title"))["revision"] == 61
        assert gm.journal_archived("bay")
        assert journal(gm, "bay", 61)[-1]["action"] == "Sail 1"
        assert json.loads(gm.gm_act("bay", "look", 60))["error"] == "stale"
        assert len(journal(gm, "bay", 61)) == 61


def test_telegram_older_pages_restart_and_reject_stale_buttons(panel):
    from test_game_panels import enter

    with panel() as ui:
        ui.gm.gm_create("bay", "Quay", "Find a pilot", "Iris")
        play(ui.gm, "bay", 1, 67, "Harbour")
        enter(ui)
        latest = ui.tap(ui.t["btn_journal"])
        assert "Harbour 67" in latest and "Harbour 61" not in latest
        older = ui.buttons()[ui.t["btn_more"]]
    with panel() as ui:
        page = ui.tap(callback=older)
        assert "Harbour 61" in page and "Harbour 62" not in page
        for _ in range(10):
            page = ui.tap(ui.t["btn_more"])
        assert "Harbour 1" in page and "Harbour 2" not in page
        assert ui.t["btn_more"] not in ui.buttons()
        assert ui.state()["revision"] == 67
        play(ui.gm, "bay", 68, 68, "Harbour")
        assert ui.t["stale"] in ui.tap(callback=older)


def test_desktop_scrolls_past_hidden_notes_and_rejects_stale_requests(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web")
    with closing(App(cfg)) as app:
        from plugins.local_web.routes import get_routes

        gm = app.registry.plugins["gm"].instance
        web = app.registry.plugins["local_web"].instance
        gm.gm_create("bay", world="Island", hero="Jo")
        play(gm, "bay", 1, 64, "North")

        def fetch(name, **params):
            query = {"party": ["bay"], **{k: [str(v)] for k, v in params.items()}}
            return get_routes(web, query)["/api/game/" + name]()

        state = fetch("state")
        assert state["journal_revision"] == 64
        assert state["journal_before"] == 50
        assert [row["turn"] for row in state["journal_entries"]] == list(range(64, 49, -1))
        assert state["journal_entries"][0]["action"] == "North 64"
        assert len(state["log"]) == 20
        for i in range(60):
            gm.gm_note("bay", f"Hidden-{i}")
        assert fetch("history", before=50, revision=64) == {"error": "stale"}
        state = fetch("state")
        assert state["journal_before"] and state["journal_revision"] == 124
        seen = list(state["journal_entries"])
        cursor = state["journal_before"]
        while cursor:
            page = fetch("history", before=cursor, revision=124)
            assert page["before"] < cursor
            cursor = page["before"]
            seen.extend(page["entries"])
        assert [row["turn"] for row in seen] == list(range(64, 0, -1))
        assert "Hidden-" not in str(seen)


def test_desktop_moves_use_the_same_party_and_sheet(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web telegram")
    cfg.telegram.admin_chats = ["72"]
    with closing(App(cfg)) as app:
        from plugins.local_web.routes import get_routes

        gm = app.registry.plugins["gm"].instance
        web = app.registry.plugins["local_web"].instance
        gm.gm_create("bay", world="Old city", hero="Jo")
        play(gm, "bay", 1, 2, "Local")
        with player(72):
            gm.gm_create("bay", world="Station", hero="Jo")
            gm.panel_action("bay", 0, "hero_add", {"name": "Kai"})
            play(gm, "bay", 2, 9, "Mobile")
        parties = get_routes(web, {})["/api/game/parties"]()["parties"]
        (link,) = (item["key"] for item in parties if item["key"] != "bay")
        calls = []
        original = gm.actor_state

        def recorded(key, hero):
            calls.append((key, hero))
            return original(key, hero)

        monkeypatch.setattr(gm, "actor_state", recorded)
        for key, hero, revision, label in [(link, "Kai", 9, "Mobile"), ("bay", "Jo", 2, "Local")]:
            query = {"party": [key], "hero": [hero]}
            calls.clear()
            sheet = get_routes(web, query)["/api/game/state"]()
            recent = sheet["recent_moves"]
            assert calls == [("bay", hero)]
            assert sheet["party"] == key and sheet["hero"]["name"] == hero
            assert sheet["revision"] == recent["last_id"] == revision
            assert not recent["busy"]
            history = get_routes(web, query)["/api/game/history"]()
            assert recent["messages"] == history["messages"][-12:]
            assert any(row["text"] == f"{label} {revision}" for row in recent["messages"])
            assert ("Mobile" if label == "Local" else "Local") not in str(recent)


def test_history_poll_does_not_rebuild_desktop_or_album(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web")
    with closing(App(cfg)) as app:
        web = app.registry.plugins["local_web"].instance
        gm = web._gm()
        gm.gm_create("bay", world="Station", hero="Iris")
        play(gm, "bay", 1, 3, "Station")
        expected = web.game_history("bay", after=2)
        assert expected["messages"][0]["text"] == "Station 3"
        rebuilt = []

        def track(fn):
            def wrapped(*args, **kwargs):
                rebuilt.append(fn.__name__)
                return fn(*args, **kwargs)

            return wrapped

        for name in ("panel_view", "assistant_card", "snapshots", "album_view"):
            monkeypatch.setattr(gm, name, track(getattr(gm, name)))
        assert web.game_history("bay", after=2) == expected
        assert web.game_history("bay", after=3)["messages"] == []
        assert web.game_history("absent") == {"error": "missing"}
        assert not rebuilt

        gm.panel_action("bay", 3, "hero_add", {"name": "Kai", "backstory": "private-test"})
        events = web.game_history("bay", after=3)["messages"]
        assert len(events) == 1 and events[0]["role"] == "gm"
        assert "Kai" in events[0]["text"] and "private-test" not in str(events)
        assert not rebuilt


def test_disabled_game_hides_parties_without_losing_them(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web")
    with closing(App(cfg)) as app:
        from plugins.local_web.routes import get_routes

        app.registry.plugins["gm"].instance.gm_create("bay", world="Island", hero="Jo")
    cfg.plugins.disabled.append("gm")
    with closing(App(cfg)) as app:
        assert app.registry.plugins["gm"].instance is None
        web = app.registry.plugins["local_web"].instance
        assert get_routes(web, {})["/api/game/parties"]() == {"parties": []}
        with pytest.raises(ValueError, match="GM is not installed"):
            web.gm_start({"party": "secret", "world": "Island", "hero": "Jo"})
    cfg.plugins.disabled.remove("gm")
    with closing(App(cfg)) as app:
        web = app.registry.plugins["local_web"].instance
        parties = get_routes(web, {})["/api/game/parties"]()["parties"]
        assert [party["key"] for party in parties] == ["bay"]
