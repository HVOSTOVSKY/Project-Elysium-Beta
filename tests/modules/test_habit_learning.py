"""Repeated player actions belong to one hero and follow the campaign clock."""

import json
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from ely.core.store import Store
from plugins.gm.plugin import GameMaster


@contextmanager
def campaign(tmp_path, lang="en"):
    gm = GameMaster()
    gm.setup(
        SimpleNamespace(
            store=Store(tmp_path / "play.db"), cfg=SimpleNamespace(locale=lang)
        )
    )
    if not gm._read("bay"):
        gm.gm_create("bay", "Port", "Find the key", "Iris")
    try:
        yield gm
    finally:
        gm.db.close()


def play(gm, message, action="wait 1", hero=""):
    revision = gm._read("bay")["turn"]
    result = json.loads(
        gm._resolve_turn(
            "bay",
            action,
            revision,
            player_text=message,
            hero=hero,
            narrate=False,
        )
    )
    assert result["revision"] == revision + 1
    return json.loads(gm.actor_state("bay", hero))


@pytest.mark.parametrize(
    "lang,sentence,what",
    [
        ("ru", "Утром я пью кофе.", "Выпить кофе"),
        ("en", "In the morning I drink coffee.", "Drink coffee"),
        ("ja", "朝、コーヒーを飲む。", "コーヒーを飲む"),
        ("zh", "早上喝咖啡。", "喝咖啡"),
    ],
)
def test_repetition_needs_two_days_and_survives_restart_and_undo(
    tmp_path, lang, sentence, what
):
    with campaign(tmp_path, lang) as gm:
        for _ in range(3):
            result = play(gm, sentence)
            assert not result.get("habits")
        play(gm, None, "wait 1440m")
    with campaign(tmp_path, lang) as gm:
        state = play(gm, sentence)
        (habit,) = state["habits"]
        assert habit["what"] == what and habit["when"] == "после сна"
        assert habit["source"] == "learned" and habit["on"]
        assert what in state["last"]
        assert what in play(gm, None, "rest 7")["last"]
        gm.rewind("bay", state["revision"] + 1, steps=2)
        assert not gm._read("bay").get("habits")
        assert len(play(gm, sentence)["habits"]) == 1


def test_context_and_counts_are_per_hero(tmp_path):
    with campaign(tmp_path) as gm:
        gm.panel_action("bay", 0, "hero_add", {"name": "Kai"})
        for i in range(3):
            play(gm, None, "rest 8", "Kai")
            state = play(gm, "Пью кофе. Пью кофе.", hero="Kai")
            if i < 2:
                assert not state.get("habits")
            assert not gm._read("bay").get("habits")
        assert state["habits"][0]["when"] == "после сна"
        assert len(state["habits"]) == 1
        gm.panel_action(
            "bay", state["revision"], "edit", {"hero": "Kai", "op": "habit", "index": 0}
        )
        for _ in range(3):
            state = play(gm, "Утром пью кофе", hero="Kai")
        assert not state["habits"][0]["on"] and len(state["habits"]) == 1


def test_no_learning_from_declined_quoted_or_other_characters_actions(tmp_path):
    with campaign(tmp_path) as gm:
        for sentence in (
            "Я не пью кофе.",
            "In the morning I don't drink coffee.",
            "Утром Кай пьёт кофе.",
            "Before bed I might drink tea.",
            "朝、コーヒーを飲まない。",
            "早上不喝咖啡。",
            "I said “Before bed I drink coffee”.",
            "[Утром пью кофе]",
            "In the morning I drink coffee?",
            "Утром хочу выпить кофе",
        ):
            state = play(gm, sentence)
            assert not state.get("habit_progress") and not state.get("habits")
        play(gm, None, "rest 8")
        play(gm, None)
        assert not play(gm, "Пью кофе.").get("habit_progress")


def test_rewind_preserves_previous_trigger_and_translates_progress(tmp_path):
    with campaign(tmp_path, "ru") as gm:
        play(gm, None, "rest 7")
        state = play(gm, "Пью кофе.")
        gm.rewind("bay", state["revision"])
    with campaign(tmp_path, "en") as gm:
        state = play(gm, "I drink coffee.")
        summary = gm.panel_view(state, state)["edit"]["habit_learning"]
        assert summary["rows"] == ["After waking · Drink coffee · 1/3"]
        assert "кофе" not in str(summary)


def test_spoken_compound_turn_caps_progress_and_requires_another_day(tmp_path):
    with campaign(tmp_path, "ru") as gm:
        sentence = "Проснувшись, умываюсь и пью кофе."
        assert json.loads(gm.play("bay", sentence, 0))["error"] == "offline"
        assert not gm._read("bay").get("habit_progress")
        gm.ctx.llm = SimpleNamespace(
            chat_json=lambda *args, **kwargs: {"verb": "look", "argument": "-"}
        )
        for turn in range(4):
            state = json.loads(gm.play("bay", sentence, turn))
            assert state["revision"] == turn + 1
        summary = gm.panel_view(state, state)["edit"]["habit_learning"]
        assert len(summary["rows"]) == 2
        assert all("3/3" in row and "день" in row for row in summary["rows"])
        play(gm, None, "wait 1440m")
        state = play(gm, "Утром пью кофе.")
        assert [row["template"] for row in state["habits"]] == ["coffee"]
        assert len(state["habit_progress"]) == 1
