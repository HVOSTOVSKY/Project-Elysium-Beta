"""Timed activities and absences on shared cards and imported parties."""

import json
import sqlite3
from contextlib import closing

import pytest
from test_campaign_employment import act, legacy, opened, restore, view
from test_campaign_npc_items import edit
from test_campaign_payers import records
from test_campaign_scene_inventory import scene

from ely.world_chat import describe_person
from tools.import_campaign import transfer

TRIPS = [
    ("ru", "делает", "уехала в экспедицию на 2 дня", "вернулась домой"),
    ("en", "Activity", "away on an expedition for 2 days", "came back home"),
    ("ja", "行動", "2日間の出張に出た", "帰宅した"),
    ("zh", "活动", "出差2天", "回家了"),
]


def source(tmp_path, card, world=None):
    src = legacy(tmp_path, [], day=2, minute=10, world=world)
    with closing(sqlite3.connect(src)) as db, db:
        db.execute("CREATE TABLE gm_npcs(party_key,name,place,card)")
        db.execute(
            "INSERT INTO gm_npcs VALUES('p','Мира','Dock',?)", (json.dumps(card),)
        )
    return src


def test_import_separate_deadlines_and_rewind(tmp_path):
    src = source(
        tmp_path,
        {
            "делает": {"что": "рисует карту", "в": 1270},
            "в отъезде": {"что": "в экспедиции", "до": 1452},
        },
        {"присутствие": {"Мира": {"статус": "далеко"}}},
    )
    raw = src.read_bytes()
    dest = tmp_path / "game.db"
    preview = transfer(src, dest, "p", "bay", with_characters=True)
    assert not dest.exists() and "в экспедиции" not in str(preview)
    transfer(src, dest, "p", "bay", with_characters=True, apply=True)
    assert src.read_bytes() == raw
    with opened(tmp_path, "ru") as gm:
        s = view(gm)
        assert s["npcs"]["Мира"]["details"]["занятие"] == "рисует карту"
        assert s["simulation"]["absent"]["Мира"]["until"] == 1452
        assert "Мира" not in s["simulation"]["nearby"]
        step = act(gm, "wait 1m")
        assert "занятие" not in step["npcs"]["Мира"].get("details", {})
        assert "Мира" not in step["simulation"]["nearby"]
    with opened(tmp_path, "ru") as gm:
        done = act(gm, "wait 1m", "Kai")
        assert "Мира" in done["simulation"]["nearby"]
        gm.rewind("bay", done["revision"], steps=1)
        assert "Мира" not in view(gm)["simulation"]["nearby"]


@pytest.mark.parametrize("lang,key,trip,back", TRIPS)
def test_trip_overrides_schedule(tmp_path, lang, key, trip, back):
    restore(tmp_path, [], minute=1439)
    with opened(tmp_path, lang) as gm:
        gm.gm_npc("bay", "Мира", card=f"{key}：{trip}", routine="00:00=Dock")
        s = view(gm)
        assert "Мира" not in s["simulation"]["nearby"]
        assert "Мира" not in s["simulation"]["routines"]
        assert s["simulation"]["absent"]["Мира"]["until"] == 4319
        act(gm, "talk Мира", reject=True)
        act(gm, "company only|Мира", reject=True)
        after = act(gm, "wait 181m")
        assert trip in describe_person(gm.panel_view(after, after), {}, "Мира")
        assert "занятие" not in after["npcs"]["Мира"].get("details", {})
        assert "Мира" not in after["simulation"]["nearby"]
        edit(gm, "reading", "Мира", key)
        assert view(gm)["simulation"]["absent"]["Мира"]["until"] == 4319
        edit(gm, back, "Мира", key)
        assert "Мира" in view(gm)["simulation"]["nearby"]
        assert "Мира" in view(gm)["simulation"]["routines"]


@pytest.mark.parametrize("lang,key,trip,back", TRIPS)
def test_activity_journal_and_explicit_return(tmp_path, lang, key, trip, back):
    restore(tmp_path, [])
    with opened(tmp_path, lang) as gm:
        gm.gm_npc("bay", "Мира")
        records(gm, f"{key} Мира：{trip}")
        assert "Мира" not in view(gm)["simulation"]["nearby"]
        act(gm, "company back|Мира")
        assert "Мира" in view(gm)["simulation"]["nearby"]
        assert trip not in str(view(gm)["npcs"]["Мира"])
        records(gm, f"{key} Мира: reading")
        assert act(gm, "wait 3")["npcs"]["Мира"]["details"]["занятие"] == "reading"
        assert "занятие" not in act(gm, "wait 1m", "Kai")["npcs"]["Мира"].get(
            "details", {}
        )


def test_prose_return_and_visit(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path, "ru") as gm:
        gm.gm_npc("bay", "Мира")
        act(gm, "visit open|Мира|tea|30")
        edit(gm, "уехала на неделю", "Мира", "activity")
        assert not view(gm)["simulation"]["visits"]
        gm.gm_mode("bay", "narrated")
        scene(gm, "Мира уехала на неделю.", "Kai")
        scene(gm, "«Мира вернулась домой», — прочитал друг.", "Iris")
        assert "Мира" not in view(gm)["simulation"]["nearby"]
        assert view(gm)["simulation"]["absent"]["Мира"]["until"] > 10000
        scene(gm, "Мира вернулась домой.", "Kai")
        assert "Мира" in view(gm)["simulation"]["nearby"]


@pytest.mark.parametrize("lang,key,trip,back", TRIPS)
def test_card_record_is_atomic_and_shared(tmp_path, lang, key, trip, back):
    restore(tmp_path, [])
    head, job = {
        "ru": ("НПС", "профессия"),
        "en": ("NPC", "profession"),
        "ja": ("人物", "職業"),
        "zh": ("角色", "职业"),
    }[lang]
    with opened(tmp_path, lang) as gm:
        gm.gm_npc("bay", "Мира", card="Old note")
        before = view(gm)
        with pytest.raises(ValueError):
            records(gm, f"{head} Мира：{key}：{trip}；unlisted: extra")
        assert before == view(gm)
        records(gm, f"{head} Мира：{key}：{trip}；{job}：painter")
        s = view(gm, "Kai")
        assert s["npcs"]["Мира"]["details"]["профессия"] == "painter"
        assert s["npcs"]["Мира"]["card"] == "Old note"
        assert "Мира" in s["simulation"]["absent"]
        act(gm, "message Мира|Any news?")
        records(gm, f"{head} Мира: {key}: {back}")
        assert "Мира" in view(gm)["simulation"]["nearby"]


def test_compact_context_includes_local_task(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        gm.gm_npc("bay", "Ada", card="activity: polishing lenses")
        gm.gm_npc("bay", "Ren", place="Hill", card="activity: preparing dyes")
        gm.gm_mode("bay", "narrated")
        original = gm.gm_story
        gm.gm_story = lambda key: json.dumps(
            json.loads(original(key)) | {"filler": "a" * 17000}
        )
        scene(gm, "Fog over the harbour.", "Iris")
        prompt = str(gm.ctx.llm.chat_json.call_args)
        assert "filler" not in prompt and "preparing dyes" not in prompt
        assert "polishing lenses" in prompt


@pytest.mark.parametrize(
    "entry",
    [
        {"делает": {"что": "reading", "в": True}},
        {"делает": {"что": "reading", "в": 1451}},
        {"делает": {"что": {}, "в": 120}},
        {"в отъезде": {"что": "trip", "до": 1.5}},
        {"в отъезде": {"что": "trip", "до": -1}},
        {"в отъезде": []},
    ],
)
def test_invalid_card_does_not_create_game(tmp_path, entry):
    dest = tmp_path / "game.db"
    with pytest.raises(ValueError):
        transfer(
            source(tmp_path, entry), dest, "p", "bay", with_characters=True, apply=True
        )
    assert not dest.exists()


@pytest.mark.parametrize(
    "text",
    [
        "не уехала",
        "not away",
        "出張の予定",
        "没有出差",
        "уехала бы",
        "away for 2 days?",
    ],
)
def test_hypothetical_absence(tmp_path, text):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        gm.gm_npc("bay", "Ada", card="activity: " + text)
        assert "Ada" in view(gm)["simulation"]["nearby"]
