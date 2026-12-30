"""Narrator context and quest transitions on a real campaign ledger."""

import json
from types import SimpleNamespace

import pytest

from ely.core.store import Store
from plugins.gm.plugin import GameMaster


@pytest.fixture
def gm(tmp_path):
    game = GameMaster()
    game.setup(
        SimpleNamespace(
            store=Store(tmp_path / "quests.db"), cfg=SimpleNamespace(locale="en")
        )
    )
    try:
        game.gm_create("bay", "Bay", "Fog", "Iris")
        game.gm_npc("bay", "Kai", who="Pilot")
        yield game
    finally:
        game.db.close()


def state(gm):
    return json.loads(gm.gm_state("bay"))


def edit(gm, value):
    gm.panel_action(
        "bay",
        state(gm)["revision"],
        "edit",
        {
            "op": "story",
            "kind": "задание",
            "value": value,
        },
    )


def test_long_campaign_preserves_the_active_assignment_in_narrator_context(gm):
    calls = []

    def respond(messages, schema, **kwargs):
        calls.append(json.loads(messages[-1]["content"]))
        return {"narration": "The lighthouse flashed."}

    gm.ctx.llm = SimpleNamespace(chat_json=respond)
    edit(gm, "Patrol | Search the shore | Find the key;Open vault")
    for i in range(8):
        edit(gm, f"Harbor {i} | Repair | Build")
    edit(gm, "+ Harbor 7")
    edit(gm, "поручить Patrol | Kai")
    data = gm._read("bay")
    data["bag"].update({f"Crate {i}": 1 for i in range(1600)})
    with gm.db.transaction():
        gm.db.execute("UPDATE gm_campaign SET world=?", (json.dumps(data),))
    assert len(gm.gm_story("bay")) > 14000
    before = state(gm)
    assert "narration" in json.loads(gm.gm_narrate("bay"))
    assert state(gm) == before
    tasks = calls[-1]["quests"]
    assert len(tasks) == 6
    assert "Harbor 7" not in str(tasks)
    assert tasks[0] == {
        "title": "Patrol",
        "goal": "Search the shore",
        "step": "Find the key",
        "assigned": "Kai",
    }
    assert "Open vault" not in str(tasks)


def play(gm, message, narration, target="Kai"):
    def respond(messages, schema, **kwargs):
        if "verb" in schema["properties"]:
            return {"verb": "talk", "argument": target}
        return {"narration": narration}

    gm.ctx.llm = SimpleNamespace(chat_json=respond)
    result = json.loads(gm.play("bay", message, state(gm)["revision"]))
    assert "error" not in result and result["narration"] == narration
    return result["quests"]


@pytest.mark.parametrize(
    "stage,order,reply",
    [
        ("Допросить начальника порта", "Kai, допроси начальника порта.", "Kai кивает."),
        (
            "Question the harbor master",
            "Kai, please question the harbor master.",
            "Kai nods.",
        ),
        ("港長に聞く", "Kai、港長に聞いてください。", "Kaiは頷いた。"),
        ("询问港长", "Kai，请询问港长。", "Kai点了点头。"),
    ],
)
def test_scene_assigns_only_the_addressed_stage(gm, stage, order, reply):
    edit(gm, "Port | Report | " + stage + ";Return")
    edit(gm, "Gate | Second | Допросить охранника склада")
    rows = play(gm, order, reply)
    assert rows[0]["этапы"][0].get("поручено") == "Kai"
    assert rows[0]["этапы"][0]["статус"] == "текущий"
    assert "поручено" not in rows[1]["этапы"][0]
    assert rows == state(gm)["quests"]
    gm.rewind("bay", state(gm)["revision"])
    assert "поручено" not in state(gm)["quests"][0]["этапы"][0]


@pytest.mark.parametrize(
    "stage,intent,report",
    [
        (
            "Допросить начальника порта",
            "Я допрашиваю начальника порта.",
            "Ирис допросила начальника порта.",
        ),
        ("Find the compass", "I look for the compass.", "Iris found the compass."),
        ("港長に聞く", "港長に聞きます。", "港長に聞いた。"),
        ("询问港长", "我去询问港长。", "我已经询问了港长。"),
    ],
)
def test_played_step_advances_once_in_same_turn(gm, stage, intent, report):
    edit(gm, f"Port | Report | {stage};{stage}")
    before = state(gm)
    rows = play(gm, intent, report)
    saved = state(gm)
    assert rows == saved["quests"]
    assert [step["статус"] for step in rows[0]["этапы"]] == ["готово", "текущий"]
    assert rows[0]["этапы"][0]["закрыто"]["ход"] == saved["revision"]
    assert saved["revision"] == before["revision"] + 1
    gm.gm_narrate("bay")
    assert state(gm) == saved
    gm.rewind("bay", saved["revision"])
    assert state(gm)["quests"] == before["quests"]


@pytest.mark.parametrize(
    "message,report",
    [
        ("Kai, don't find the compass.", "Iris found the compass."),
        ("Kai, please don't find the compass.", "Kai nods."),
        ("I look for the compass.", "Iris almost found the compass."),
        ("I look for the compass.", "Iris found the compass? Nobody knew."),
        ("I look for the compass.", "What if Iris found the compass?"),
        ("I look for the compass.", "Iris found the compass in a dream."),
        ("I look for the compass.", "Iris said, “I found the compass.”"),
        ("I look for the compass.", "Kai found the compass."),
        ("I look for water.", "Iris found the compass."),
        ("Mira, please find the compass.", "Kai nods."),
    ],
)
def test_no_step_from_speculation_or_another_speaker(gm, message, report):
    edit(gm, "Port | Report | Find the compass")
    before = state(gm)["quests"]
    assert play(gm, message, report) == before


def test_competing_writer_during_narration_cannot_claim_a_saved_step(gm, monkeypatch):
    edit(gm, "Port | Report | Find the compass")
    before = state(gm)
    original = gm._narrate

    def race(campaign, preview, *, expected, expected_world):
        assert expected_world == gm._read_snapshot(campaign)[0]
        assert expected == before["revision"] + 1
        result = original(campaign, preview, expected=expected, expected_world=expected_world)
        edit(gm, "поручить Port | Kai")
        return result

    gm.ctx.llm = SimpleNamespace(
        chat_json=lambda *_a, **_k: {"narration": "Iris found the compass."}
    )
    monkeypatch.setattr(gm, "_narrate", race)
    result = json.loads(
        gm._resolve_turn(
            "bay", "look", before["revision"], player_text="I look for the compass."
        )
    )
    actual = state(gm)
    assert actual["quests"][0]["этапы"][0]["поручено"] == "Kai"
    assert result.get("narration_error") == "stale"
    assert result["quests"] == actual["quests"]


@pytest.mark.parametrize(
    "stage,intent,report",
    [
        (
            "Допросить начальника порта",
            "Я иду к начальнику порта.",
            "Ирис допросит начальника порта завтра.",
        ),
        (
            "Допросить начальника порта",
            "Я иду к начальнику порта.",
            "Ирис узнала адрес начальника порта.",
        ),
        (
            "Допросить начальника порта",
            "Я иду к начальнику порта.",
            "Допрос начальника порта ещё впереди.",
        ),
        ("Find the compass", "I hide the compass.", "Iris found the compass."),
        ("询问港长", "我准备询问港长。", "我还没有询问港长。"),
        ("港長に聞く", "港長に聞きます。", "港長に聞いたかもしれない。"),
    ],
)
def test_matching_nouns_are_not_proof(gm, stage, intent, report):
    edit(gm, "Visit | Goal | " + stage)
    before = state(gm)["quests"]
    assert play(gm, intent, report) == before


def test_dialogue_respects_language_barrier_and_duplicate_titles(gm):
    edit(gm, "Port | Report | Find the compass")
    edit(gm, "Bridge | Lost | Find the compass")
    before = state(gm)["quests"]
    assert play(gm, "Kai, please find the compass.", "Kai nods.") == before
    assert play(gm, "I look for the compass.", "Iris found the compass.") == before
    edit(gm, "+ Bridge")
    for who, language in [("", "Coastal"), ("Kai", "River")]:
        gm.panel_action(
            "bay",
            state(gm)["revision"],
            "edit",
            {
                "op": "lang",
                "name": who,
                "value": language,
            },
        )
    before = state(gm)["quests"]
    assert play(gm, "Kai, please find the compass.", "Kai nods.") == before
    assert play(gm, "I look for the compass.", "Iris found the compass.") == before
