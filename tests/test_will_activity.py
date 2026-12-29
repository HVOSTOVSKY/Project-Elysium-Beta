"""Exercise the installed journal against current campaigns and older game sessions."""

import time
from contextlib import closing
from datetime import datetime

import pytest
from test_workstation_port import prepare

from ely.app import App
from ely.conversation import Conversations
from plugins.will.diary import day_bounds, diary_day, material


@pytest.fixture()
def companions(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm will")
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        yield chat, app.registry.services["will"]


def test_current_game_delays_interruptions_only_for_its_owner(companions):
    chat, will = companions
    for scope, title in (("default", "Остров"), ("visitor", "Чужая партия")):
        local = scope == "default"
        assert title in chat.reply(
            scope, f"/gm new port | {title} | Найти карту | Ира | История", local=local
        )
        chat.reply(scope, "/gm do port work", local=local)
    now = time.time()
    store = chat.app.store
    store.db.execute("UPDATE gm_activity SET ts=? WHERE scope='default'", (now - 60,))
    store.db.execute("UPDATE gm_activity SET ts=? WHERE scope='visitor'", (now - 10,))
    today = datetime.fromtimestamp(now - 60).strftime("%Y-%m-%d")
    text = material(store, will.mood, today, will.owner_scopes())
    assert "Остров" in text and "Чужая партия" not in text
    see = will.look(now)
    assert see["game"] == now - 60
    assert see["owner"] >= see["game"]


def test_older_game_is_counted_without_quoting_players(companions):
    chat, will = companions
    store = chat.app.store
    for sid, scope, count in (
        ("old-игра-one", "web:local", 2),
        ("private-игра-two", "web:guest", 3),
        ("other-игра-three", "telegram:73", 4),
    ):
        store.open_session(sid, scope=scope)
        for _ in range(count):
            store.log(sid, "user", "session-secret")
        store.log(sid, "assistant", "narrator-secret")
        store.log(sid, "user", "[Служебно: продолжить]")
        store.add_episode(sid, "spoiler-secret", "", scope=scope)
    today = datetime.now().strftime("%Y-%m-%d")
    text = material(store, will.mood, today, will.owner_scopes())
    assert "secret" not in text
    assert "Вы играли вместе" in text and "2 хода" in text
    assert "Хозяин писал тебе 0 раз" in text
    assert "Вы играли вместе" not in material(store, will.mood, today, [])


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="requires tzset")
def test_diary_uses_calendar_day_across_clock_change(monkeypatch):
    try:
        with monkeypatch.context() as local:
            local.setenv("TZ", "EST5EDT,M3.2.0,M11.1.0")
            time.tzset()
            for day, hours in (("2026-03-08", 23), ("2026-11-01", 25)):
                start, end = day_bounds(day)
                assert end - start == hours * 3600
                assert datetime.fromtimestamp(end).hour == 0
            just_after_midnight = datetime(2026, 3, 9, 0, 30).timestamp()
            assert diary_day(just_after_midnight) == "2026-03-08"
    finally:
        time.tzset()


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="requires tzset")
def test_quiet_until_morning_uses_local_time(monkeypatch):
    from plugins.will.plugin import QUIET, _next_morning

    try:
        with monkeypatch.context() as local:
            local.setenv("TZ", "EST5EDT,M3.2.0,M11.1.0")
            time.tzset()
            for month, day in ((3, 7), (10, 31)):
                night = datetime(2026, month, day, 22)
                wake = datetime.fromtimestamp(_next_morning(night.timestamp()))
                assert wake.hour == QUIET[1]
                assert (wake.date() - night.date()).days == 1
    finally:
        time.tzset()


def test_unscoped_game_only_suppresses_interruptions():
    import sqlite3
    from types import SimpleNamespace

    from plugins.will import activity
    from plugins.will.plugin import WillPlugin

    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE messages(id INTEGER PRIMARY KEY,session_id,role,content,ts)")
        db.executemany("INSERT INTO messages(session_id,role,content,ts) VALUES(?,?,?,?)", [
            ("web-local", "user", "local", 1),
            ("p-игра-1", "user", "private", 2),
            ("other", "user", "private", 3),
            ("will-study-1", "assistant", "private", 4),
        ])
        will = WillPlugin()
        will.app = SimpleNamespace(store=SimpleNamespace(db=db), registry=SimpleNamespace(plugins={}))
        assert activity.presence(will) == (1, 2)
        assert activity.recent_topics(will) == [("local", 1)]
        assert will.recent_studies() == "ничего"


@pytest.mark.parametrize("enabled", [False, True])
def test_creative_outcomes_require_opt_in_and_delay_only_the_failed_domain(
    tmp_path, monkeypatch, enabled
):
    from plugins.will import creative

    cfg = prepare(tmp_path, monkeypatch, "will")
    with (tmp_path / "ely.toml").open("a") as stream:
        stream.write(f'\n[will]\nenabled={str(enabled).lower()}\n')
    cfg = type(cfg).load(tmp_path / "ely.toml")
    now = 1_800_000_000
    event = {"id": "gallery", "domain": "art", "status": "failed", "title": "Lanterns"}
    with closing(App(cfg)) as app:
        will = app.registry.services["will"]
        will.clock = lambda: now
        for scope in ("guest", "will", "will"):
            app.bus.emit("creative.finished", hook_timeout=5.0, scope=scope, **event)
        assert not app.store.facts_table("will")
        assert creative.agenda(will, "art") == ("read" if enabled else "art")
        assert creative.agenda(will, "design") == "design"
        now += 10 * 3600
        assert creative.agenda(will, "art") == "art"
    with closing(App(cfg)) as app:
        recent = app.registry.services["will"].mood["creative"].get("recent", [])
        assert len(recent) == int(enabled)
        if enabled:
            assert recent[0]["status"] == "failed"
