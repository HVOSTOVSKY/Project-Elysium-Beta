"""Check mood cues with both the plugin and its standalone implementation."""

from types import SimpleNamespace

import pytest

from ely.core import affect
from ely.core.store import Store
from ely.kernel.bus import Event
from modules.companion.affect import model
from modules.companion.affect.plugin import AffectPlugin


@pytest.mark.parametrize("engine", [model, affect])
@pytest.mark.parametrize("text", [
    "У нас отвалился туннель для мини-приложения.",
    "Как проходит процедура установки?",
    "Ты мне не надоела.",
    "Это не срочно.",
    "Ты не дура.",
    "Я не люблю тебя.",
    "Не быстрее.",
    "Благодаря настройке всё работает.",
])
def test_substrings_and_negated_cues_do_not_trigger_mood(engine, text):
    assert engine.from_user_text(text) == ({}, "")


@pytest.mark.parametrize("engine", [model, affect])
def test_urgency_preserves_the_other_dimensions(engine):
    for calm, text, expected in [
        ("Спасибо", "Спасибо!!", 0.4),
        ("Отвали", "Отвали, срочно!", -0.5),
        ("Ты не права", "Ты не права, сделай быстрее", -0.15),
    ]:
        delta, reason = engine.from_user_text(calm)
        urgent, why = engine.from_user_text(text)
        assert reason and why == reason
        assert urgent["valence"] == delta["valence"] == expected
        assert urgent["arousal"] == pytest.approx(delta["arousal"] + 0.3)
    assert engine.from_user_text("Не круто вчера, а сегодня круто!")[0]["valence"] > 0
    assert engine.from_user_text("Я устала")[0]["valence"] < 0


def test_mood_changes_once_for_a_direct_message(tmp_path):
    store = Store(tmp_path / "mood.db")
    bus = SimpleNamespace(emit=lambda *a, **kw: None)
    plugin = AffectPlugin()
    try:
        plugin.setup(SimpleNamespace(store=store, bus=bus, cfg=SimpleNamespace(affect={})))
        turn = {"scope": "default", "session": "web-local", "turn_id": "a"}
        for text in ("Отвалился туннель", "Он сказал «отвали»", "Ты не надоела"):
            plugin.on_turn_start(Event("turn.start", {**turn, "text": text}))
        assert not store.mood("default")["note"]
        for _ in range(2):
            plugin.on_turn_start(Event("turn.start", {**turn, "text": "Спасибо!!"}))
        row = store.mood("default")
        assert row["valence"] == pytest.approx(0.4)
        assert row["arousal"] == pytest.approx(0.45)
        assert not store.mood("web:guest")["note"]
    finally:
        store.db.close()
