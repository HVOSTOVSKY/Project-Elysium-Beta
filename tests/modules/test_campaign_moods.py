"""Short-lived emotions belong to the contact and follow the shared game clock."""

import json
import sqlite3
from contextlib import closing

import pytest
from test_campaign_employment import act, legacy, opened, restore, view
from test_campaign_payers import records
from test_campaign_scene_inventory import scene

from ely.world_chat import describe_person
from tools.import_campaign import transfer

CASES = [
    ("ru", "Эмоция", "обижена", "2 ч", "Ада обнимает тебя."),
    ("en", "Emotion", "upset", "2 hours", "Ада hugs you."),
    ("ja", "感情", "不機嫌", "2時間", "Адаがあなたを抱きしめた。"),
    ("zh", "情绪", "不高兴", "2小时", "Ада拥抱了你。"),
]


def moods(gm, who="Ада"):
    return json.loads(gm.gm_npcs("bay"))[who].get("emotions", [])


@pytest.mark.parametrize("lang,head,feeling,span,prose", CASES)
def test_contact_clock(tmp_path, lang, head, feeling, span, prose):
    restore(tmp_path, [], minute=1439)
    with opened(tmp_path, lang) as gm:
        gm.gm_npc("bay", "Ада")
        records(gm, f"{head} Ада：{feeling} | {span}")
        expected = [{"text": feeling, "until": 1559}]
        assert moods(gm) == expected
        state = view(gm, "Kai")
        assert state["simulation"]["minutes"] == 1439
        assert feeling in describe_person(gm.panel_view(state, state), {}, "Ада")
        assert json.loads(gm.gm_story("bay"))["simulation"]["emotions"]["Ада"] == [
            {"text": feeling, "remaining_minutes": 120}
        ]
        act(gm, "wait 119m")
        assert moods(gm) == expected
    with opened(tmp_path, lang) as gm:
        done = act(gm, "wait 1m", "Kai")
        assert not moods(gm)
        assert not done["simulation"].get("emotions")
        gm.rewind("bay", done["revision"], steps=1)
        assert moods(gm) == expected
        records(gm, f"{head} Ада: —")
        assert not moods(gm)


def test_limits_refresh_and_ambiguity(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        for name in ("Ada Lake", "Ada Bell", "Kai West"):
            gm.gm_npc("bay", name)
        records(
            gm,
            "Emotion Ada Lake: tense | полчаса\nEmotion Ada Lake: pleased | 60 days\nEmotion Ada Lake: calm",
        )
        records(gm, "Emotion Ada Lake: Tense; 10 min")
        assert [m["until"] for m in moods(gm, "Ada Lake")] == [43920, 2160, 750]
        records(gm, "Emotion Ada Lake: tense | 1h\nEmotion Ada Lake: curious | 2 days")
        result = moods(gm, "Ada Lake")
        assert [m["text"] for m in result] == ["calm", "tense", "curious"]
        assert result[1]["until"] == 780
        for bad in (
            "Ada: upset",
            "Ada Lake: excited | 0h",
            "Ada Lake: angry | unknown",
            "Nobody: shocked",
        ):
            before = view(gm)
            with pytest.raises(ValueError):
                records(gm, "Emotion Kai West: afraid\nEmotion " + bad)
            assert view(gm) == before


@pytest.mark.parametrize("include", [False, True])
def test_import_moods_by_consent(tmp_path, include):
    src = legacy(tmp_path, [], day=2, minute=720)
    with closing(sqlite3.connect(src)) as db, db:
        db.execute("CREATE TABLE gm_npcs(party_key,name,place,card)")
        db.execute(
            "INSERT INTO gm_npcs VALUES('p','Ада','Dock',?)",
            (
                json.dumps(
                    {
                        "эмоции": [
                            {"что": "calm", "до": 2160},
                            {"что": "worried", "до": 2220, "unused": "redacted"},
                        ]
                    }
                ),
            ),
        )
    raw = src.read_bytes()
    dest = tmp_path / "game.db"
    plan = transfer(src, dest, "p", "bay", with_characters=include)
    assert not dest.exists() and "worried" not in str(plan)
    assert transfer(
        src, dest, "p", "bay", with_characters=include, apply=True
    ) == plan | {"applied": True}
    assert src.read_bytes() == raw
    with opened(tmp_path) as gm:
        assert moods(gm) == ([{"text": "worried", "until": 2220}] if include else [])
        assert "redacted" not in gm.gm_npcs("bay")
        act(gm, "wait 1")
        assert not moods(gm)


@pytest.mark.parametrize("lang,head,feeling,span,prose", CASES)
def test_narrated_emotion_is_not_a_permanent_trait(
    tmp_path, lang, head, feeling, span, prose
):
    restore(tmp_path, [])
    with opened(tmp_path, lang) as gm:
        gm.gm_npc("bay", "Ада")
        gm.gm_npc("bay", "Ren", place="Tower")
        gm.gm_mode("bay", "narrated")
        records(gm, "Emotion Ren: faraway")
        result = scene(gm, prose, "Iris")
        until = result["simulation"]["minutes"] + 1440
        assert moods(gm) == [
            {"text": gm.lines["knowledge"]["emotion_warm"], "until": until}
        ]
        assert "faraway" not in str(json.loads(gm.gm_story("bay"))["npcs"])
        original = gm.gm_story
        gm.gm_story = lambda key: json.dumps(
            json.loads(original(key)) | {"filler": "z" * 16000}
        )
        scene(gm, prose, "Iris")
        prompt = str(gm.ctx.llm.chat_json.call_args)
        assert "filler" not in prompt and "faraway" not in prompt
        assert gm.lines["knowledge"]["emotion_warm"] in prompt
        assert len(moods(gm)) == 1 and moods(gm)[0]["until"] == until


def test_event_boundaries_and_clear_nearby(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path, "ru") as gm:
        gm.gm_npc("bay", "Мира")
        gm.gm_npc("bay", "Виктор")
        gm.gm_npc("bay", "Ren", place="Tower")
        gm.gm_mode("bay", "narrated")
        scene(
            gm,
            "Виктор не угрожает. Мира обнимает Виктора. Если Мира обнимает тебя, ты улыбаешься. «Виктор угрожает!» Ren hugs you. Варианты: Мира обнимает тебя.",
            "Iris",
        )
        assert not any(moods(gm, who) for who in ("Мира", "Виктор", "Ren"))
        res = scene(gm, "Ты отказываешь Мире. Виктор угрожает тебе.", "Iris")
        now = res["simulation"]["minutes"]
        assert moods(gm, "Мира")[0]["until"] == now + 1440
        assert moods(gm, "Виктор")[0]["until"] == now + 2880
        records(gm, "Эмоция Ren: досада")
        records(gm, "Эмоции рядом: —")
        assert not moods(gm, "Мира") and not moods(gm, "Виктор") and moods(gm, "Ren")
        act(gm, "wait 24")
        assert not moods(gm, "Ren")


def test_hearing_a_rumour_changes_only_the_listener(tmp_path):
    from test_campaign_rumors import copy_party

    src = copy_party(tmp_path)
    transfer(
        src,
        tmp_path / "game.db",
        "p",
        "bay",
        apply=True,
        with_knowledge=True,
        with_rumors=True,
    )
    with opened(tmp_path) as gm:
        gm.panel_action("bay", view(gm)["revision"], "system_toggle", {"name": "needs"})
        act(gm, "wait 1m")
        assert moods(gm, "Zee")
        expected = gm.lines["knowledge"]["emotion_rumor"]
        assert moods(gm, "Zee") == [{"text": expected, "until": 4320}]
        assert not moods(gm, "Jo") and not moods(gm, "Bo")
        assert "Missing ferry" not in str(moods(gm, "Zee"))
        act(gm, "wait 24")
        assert moods(gm, "Bo")[0]["until"] == 5760
        act(gm, "wait 24")
        assert not moods(gm, "Zee") and moods(gm, "Bo")


def test_stale_confirmation_and_offline_retry(tmp_path):
    from types import SimpleNamespace
    from unittest.mock import Mock

    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        gm.gm_npc("bay", "Ада")
        gm.gm_mode("bay", "narrated")
        old = view(gm)["revision"]
        gm.ctx.llm = SimpleNamespace(chat_json=Mock(return_value={}))
        pending = act(gm, "look")
        assert not moods(gm)
        gm.ctx.llm.chat_json.return_value = {"narration": "Ада hugs you."}
        revision = pending["revision"]
        gm.retry_narration("bay", revision)
        after = view(gm)
        assert len(moods(gm)) == 1
        assert after["simulation"]["minutes"] == pending["simulation"]["minutes"]
        gm.retry_narration("bay", revision)
        assert json.loads(gm.play("bay", "Nearby emotions: —", old)).get("error")
        assert after == view(gm)
        snapshot = gm._read("bay")
        gm._story_for("bay", snapshot)
        assert snapshot["npcs"]["Ада"]["emotions"] == moods(gm)
