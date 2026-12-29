"""Recent lines and independent action stay distinct from permanent speech style."""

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
    (
        "ru",
        "Реплика",
        "«Жди меня у маяка!»",
        "Реплики рядом",
        "Мира сама предложила план.",
        "Письмо от Виктора пришло ночью.",
        "Инициатива",
    ),
    (
        "en",
        "Quote",
        '"Wait by the lighthouse!"',
        "Nearby quotes",
        "Мира offered a plan on her own.",
        "A letter from Виктор arrived.",
        "Initiative",
    ),
    (
        "ja",
        "台詞",
        "「灯台で待って！」",
        "周囲の台詞",
        "Мираが自分から話しかけた。",
        "Викторから手紙が届いた。",
        "自発行動",
    ),
    (
        "zh",
        "台词",
        "“在灯塔旁等我！”",
        "在场台词",
        "Мира主动提出了计划。",
        "收到了Виктор的来信。",
        "主动行动",
    ),
]


def npc(gm, name="Мира"):
    return json.loads(gm.gm_npcs("bay"))[name]


@pytest.mark.parametrize("lang,head,phrase,clear,offer,letter,initiative", CASES)
def test_quote_memory(tmp_path, lang, head, phrase, clear, offer, letter, initiative):
    restore(tmp_path, [], minute=1439)
    with opened(tmp_path, lang) as gm:
        gm.gm_npc("bay", "Мира", voice="quiet")
        gm.gm_npc("bay", "Виктор", place="Hill")
        records(gm, f"{head} Мира：{phrase}\n{head} Виктор: Sealed letter")
        rows = [{"text": phrase[1:-1], "until": 1799}]
        assert npc(gm)["quotes"] == rows
        s = view(gm)
        assert phrase[1:-1] in describe_person(gm.panel_view(s, s), {}, "Мира")
        story = json.loads(gm.gm_story("bay"))
        assert story["simulation"]["recent_lines"] == {"Мира": [phrase[1:-1]]}
        assert "Sealed letter" not in str(story["npcs"])
        act(gm, "wait 359m")
    with opened(tmp_path, lang) as gm:
        assert npc(gm)["quotes"] == rows
        before = view(gm)
        with pytest.raises(ValueError):
            records(gm, f"{head} Мира: {phrase}")
        assert before == view(gm)
        done = act(gm, "wait 1m", "Kai")
        assert "quotes" not in npc(gm) and "quotes" not in npc(gm, "Виктор")
        assert npc(gm)["voice"] == "quiet"
        gm.rewind("bay", done["revision"], steps=1)
        records(gm, f"{clear}: —")
        assert (
            "quotes" not in npc(gm)
            and npc(gm, "Виктор")["quotes"][0]["text"] == "Sealed letter"
        )


@pytest.mark.parametrize("lang,head,phrase,clear,offer,letter,initiative", CASES)
def test_initiative_uses_played_turns(
    tmp_path, lang, head, phrase, clear, offer, letter, initiative
):
    restore(tmp_path, [])
    with opened(tmp_path, lang) as gm:
        gm.gm_npc("bay", "Мира")
        gm.gm_npc("bay", "Виктор", place="Hill")
        gm.gm_mode("bay", "narrated")
        scene(gm, offer + " " + letter, "Iris")
        assert npc(gm)["initiative_left"] == 3
        assert npc(gm, "Виктор")["initiative_left"] == 3
        records(gm, f"{head} Мира: {phrase}")
        assert npc(gm)["initiative_left"] == 3
        original = gm.gm_story
        gm.gm_story = lambda key: json.dumps(
            json.loads(original(key)) | {"filler": "a" * 17000}
        )
        scene(gm, "The lamp flickers.", "Kai")
        prompt = str(gm.ctx.llm.chat_json.call_args)
        assert (
            "filler" not in prompt
            and "recent_initiative" in prompt
            and phrase[1:-1] in prompt
        )
        assert npc(gm)["initiative_left"] == 2
        scene(gm, "The door opens.", "Kai")
        assert npc(gm)["initiative_left"] == 1
        after = scene(gm, "The light fades.", "Iris")
        assert "initiative_left" not in npc(gm)
        gm.rewind("bay", after["revision"], steps=1)
        assert npc(gm)["initiative_left"] == 1
        records(gm, f"{initiative}: —")
        assert "initiative_left" not in npc(gm)
        assert npc(gm)["quotes"]


def test_quotes_and_initiative_require_host(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        gm.gm_npc("bay", "Ada Moss")
        gm.gm_npc("bay", "Ada Fox")
        records(gm, "Quote Ada Moss: one\nQuote Ada Moss: two\nQuote Ada Moss: three")
        assert [q["text"] for q in npc(gm, "Ada Moss")["quotes"]] == ["two", "three"]
        before = view(gm)
        for command in [
            "Quote Ada Fox: hello",
            "Quote Ada Moss: -",
            "Nearby quotes: -",
            "Initiative: -",
        ]:
            assert json.loads(
                gm.play("bay", command, before["revision"], manage=False)
            ).get("error")
            assert before == view(gm)
        with pytest.raises(ValueError):
            records(gm, "Quote Ada Moss: hi\nQuote Ada: Wrong")
        assert before == view(gm)
        gm.gm_mode("bay", "narrated")
        scene(
            gm,
            "Ada spoke first. Ada Fox did not speak first. If Ada Moss spoke first, I would listen. «Ada Fox spoke first.» Options: Ada Fox spoke first.",
            "Iris",
        )
        assert "initiative_left" not in npc(gm, "Ada Moss")
        assert "initiative_left" not in npc(gm, "Ada Fox")


@pytest.mark.parametrize(
    "cards,facts", [(True, True), (True, False), (False, True), (False, False)]
)
def test_import_dialogue_requires_review(tmp_path, cards, facts):
    src = legacy(
        tmp_path,
        [],
        minute=600,
        world={"ходов": 17, "инициатива": {"Мира": 16, "unknown": 17}},
    )
    with closing(sqlite3.connect(src)) as db, db:
        db.execute("CREATE TABLE gm_npcs(party_key,name,place,card)")
        db.execute(
            "INSERT INTO gm_npcs VALUES('p','Мира','Dock',?)",
            (
                json.dumps(
                    {
                        "реплики": [
                            {"что": "Expired", "до": 600},
                            {"что": "Remember the key", "до": 700, "extra": "ignored"},
                        ]
                    }
                ),
            ),
        )
    dest = tmp_path / "game.db"
    before = src.read_bytes()
    flags = {"with_characters": cards, "with_facts": facts}
    plan = transfer(src, dest, "p", "bay", **flags)
    assert "Remember" not in str(plan)
    assert transfer(src, dest, "p", "bay", apply=True, **flags) == plan | {
        "applied": True
    }
    assert before == src.read_bytes()
    with opened(tmp_path) as gm:
        assert npc(gm).get("quotes", []) == (
            [{"text": "Remember the key", "until": 700}] if cards and facts else []
        )
        assert npc(gm).get("initiative_left") == (2 if cards else None)
        assert "unknown" not in str(view(gm)["simulation"].get("recent_initiative", {}))


@pytest.mark.parametrize(
    "choice",
    [
        "«Go.» Options: Ada spoke first.",
        "「了解」選択肢：アダが自分から話しかけた。",
        "“好”选项：阿达主动提出了计划。",
        "«Да!» Варианты: Ада первой заговорила.",
    ],
)
def test_options_after_quoted_speech_are_not_world_events(choice):
    from plugins.gm.scene_reports import sentences

    assert list(sentences(choice)) == ["‹quoted›"]
