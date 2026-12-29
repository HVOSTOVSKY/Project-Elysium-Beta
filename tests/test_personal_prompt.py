"""Exercise installed private context hooks without a model or a network."""

import time
from contextlib import closing
from datetime import datetime

import pytest
from test_workstation_port import prepare

from ely.app import App


def prompt(app, scope="default", warm=False):
    event = app.bus.emit(
        "prompt.build",
        session="s",
        scope=scope,
        role="admin",
        warm=warm,
        chunks=[],
        drop=[],
        tail=[],
    )
    return "\n".join(event.get("tail"))


@pytest.mark.parametrize(
    "locale,feeling,guard",
    [
        ("ru", "грустно", "Не начинай тему первым"),
        ("en", "sad", "Do not bring"),
        ("zh", "难过", "不要主动"),
        ("ja", "悲し", "自分から"),
    ],
)
def test_localized_transient_context(tmp_path, monkeypatch, locale, feeling, guard):
    cfg = prepare(tmp_path, monkeypatch, "affect habits")
    cfg.locale = locale
    with closing(App(cfg)) as app:
        mood = app.registry.services["affect"]
        mood.nudge("default", {"valence": -0.8, "energy": 1}, "private raw event")
        now = time.time()
        dt = datetime.fromtimestamp(now)
        hid = app.store.habits_upsert(
            "default",
            "synth",
            dt.weekday(),
            episode_ids=[1],
            count=4,
            span_days=28,
            confidence=0.92,
            mean_hour=dt.hour,
            first_seen=now - 28 * 86400,
            updated=now - 1,
        )
        app.store.db.execute(
            "UPDATE habit_candidates SET status='confirmed',prepared_at=?,prepared=? WHERE id=?",
            (now, "private patch", hid),
        )
        text = prompt(app)
        assert feeling in text and "private raw event" not in text
        assert "synth" in text and guard in text and text.count("private patch") == 1
        for other in [prompt(app, warm=True), prompt(app, scope="telegram:73")]:
            assert feeling not in other and "private patch" not in other


@pytest.mark.parametrize(
    "event,payload",
    [
        ("memory.recalled", {"episode_id": 82, "valence": 0.9}),
        (
            "learning.outcome",
            {"id": "review:8", "status": "validated", "summary": "raw lesson"},
        ),
    ],
)
def test_linked_mood_tracks_feedback_once(tmp_path, monkeypatch, event, payload):
    cfg = prepare(tmp_path, monkeypatch, "telegram affect")
    cfg.telegram.enabled = True
    cfg.telegram.admin_chats = ["72", "73"]
    cfg.telegram.mood_chat = "72"
    with closing(App(cfg)) as app:
        mood = app.registry.services["affect"]
        app.bus.emit(event, scope="telegram:73", **payload)
        assert mood.snapshot()["valence"] == 0
        app.bus.emit(event, scope="telegram:72", **payload)
        state = mood.snapshot("web:local")
        assert state["valence"] > 0
        assert "raw lesson" not in state["note"]
        app.bus.emit(event, scope="telegram:72", **payload)
        assert mood.snapshot()["valence"] == state["valence"]
        cfg.telegram.allowed_chats = ["73"]
        app.bus.emit(
            event, scope="telegram:72", **dict(payload, episode_id=83, id="review:9")
        )
        assert mood.snapshot()["valence"] == state["valence"]
        assert mood.snapshot("telegram:73")["valence"] == 0
