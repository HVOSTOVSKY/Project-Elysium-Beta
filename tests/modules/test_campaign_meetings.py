"""Exercise introductions through party records, played scenes and classic saves."""

import json

import pytest
from test_campaign_activity import source
from test_campaign_employment import opened, restore, view
from test_campaign_payers import records
from test_campaign_scene_inventory import scene

from ely.world_chat import describe_person
from tools.import_campaign import transfer

CASES = [
    (
        "ru",
        "НПС",
        "облик",
        "Знакомство",
        "слышала",
        "назвалась",
        "знает её",
        "оба",
        "Знакомства рядом",
        "незнакомы",
        "Вы слышали имя",
    ),
    (
        "en",
        "NPC",
        "appearance",
        "Introduction",
        "heard",
        "introduced",
        "knows me",
        "both",
        "Nearby introductions",
        "strangers",
        "You have heard",
    ),
    (
        "ja",
        "人物",
        "外見",
        "面識",
        "名前を聞いた",
        "名乗った",
        "こちらの名前を知っている",
        "お互い",
        "周囲の面識",
        "初対面",
        "名前を聞いた",
    ),
    (
        "zh",
        "角色",
        "外貌",
        "认识",
        "听说过",
        "已介绍",
        "知道我的名字",
        "双方",
        "在场关系",
        "陌生人",
        "听过名字",
    ),
]


def details(gm, name="Lea"):
    return json.loads(gm.gm_npcs("bay"))[name]


def names(gm, name="Lea"):
    row = details(gm, name).get("meeting", {})
    return (
        row.get("hero_knows", True),
        row.get("npc_knows", True),
        row.get("heard", False),
    )


@pytest.mark.parametrize(
    "lang,card,look,header,heard,named,knows,both,near,reset,hint", CASES
)
def test_first_card_and_direction(
    tmp_path, lang, card, look, header, heard, named, knows, both, near, reset, hint
):
    restore(tmp_path, [])
    with opened(tmp_path, lang) as gm:
        records(
            gm,
            f"{card} Lea：{look}：Blue scarf；profession: surveyor; fact: Lost the map",
        )
        assert names(gm) == (False, False, False)
        assert "Lea" in view(gm)["simulation"]["nearby"]
        assert "lea" not in view(gm)["npcs"]
        prompt = json.loads(gm.gm_story("bay"))
        assert prompt["simulation"]["meetings"]["Lea"]["call_as"] == "Blue scarf"
        assert "Lost the map" not in str(prompt) and "surveyor" not in str(
            prompt["npcs"]
        )
        assert "Lost the map" in str(details(gm))
        records(gm, f"{header} Lea：{heard}")
        assert names(gm) == (False, False, True)
        state = view(gm)
        assert hint in describe_person(gm.panel_view(state, state), {}, "Lea")
        with pytest.raises(ValueError):
            records(gm, f"{header} Lea：{heard}")
        assert state == view(gm)
        records(gm, f"{card} Lea: age: 30")
        assert names(gm) == (False, False, True)
    with opened(tmp_path, lang) as gm:
        records(gm, f"{header} Lea: {knows}")
        assert names(gm) == (False, True, True)
        records(gm, f"{header} Lea: {named}")
        assert names(gm) == (True, True, False)
        assert not json.loads(gm.gm_story("bay"))["simulation"]["meetings"]
        assert "Lost the map" in str(json.loads(gm.gm_story("bay"))["npcs"])
        gm.rewind("bay", view(gm)["revision"], steps=1)
        assert names(gm) == (False, True, True)
        records(gm, f"{header} Lea: —")
        records(gm, f"{header} Lea: {named}")
        assert names(gm) == (True, False, False)
        records(gm, f"{header} Lea: {both}")
        gm.gm_npc("bay", "Ren", place="Hill")
        records(gm, f"{near}: {reset}")
        assert names(gm) == (False, False, False)
        assert names(gm, "Ren") == (True, True, False)
        records(gm, f"{header} Ren: -")
        records(gm, f"{near}: {both}")
        assert names(gm) == (True, True, False)
        assert names(gm, "Ren") == (False, False, False)


@pytest.mark.parametrize(
    "bad",
    [
        "NPC Lea: name only",
        "NPC Lea: age: -",
        "NPC Lea: unknown: thing",
        "NPC Lea: +2",
        "NPC Iris: age: 30",
        "NPC KAI: age: 30",
        "NPC A|B: age: 30",
        "NPC Lea: profession: pilot; wrong: extra",
        "NPC Lea: wallet: 4",
        "NPC Lea: age: 30\nIntroduction Lea: unclear",
        "Introduction Lea: both",
        "NPC Ada: age: 27",
        "Activity Lea: writing",
        "NPC __proto__: age: 30",
    ],
)
def test_card_guard(tmp_path, bad):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        gm.gm_npc("bay", "Ada Bell")
        gm.gm_npc("bay", "Ada Moon")
        original = view(gm)
        with pytest.raises(ValueError):
            records(gm, bad)
        assert view(gm) == original


def test_classic_knowledge_is_opt_in(tmp_path):
    world = {
        "знакомство": {
            "Мира": {"она": False, "он": True, "слышал": True, "прозвище": "Лоцман"},
            "Иная": {"она": False, "он": False},
        }
    }
    src = source(tmp_path, {"облик": "Синий шарф"}, world)
    original = src.read_bytes()
    for with_cards in (True, False):
        root = tmp_path / str(with_cards)
        root.mkdir()
        target = root / "game.db"
        flags = {"with_characters": with_cards}
        preview = transfer(src, target, "p", "bay", **flags)
        assert "Лоцман" not in str(preview) and not target.exists()
        assert transfer(src, target, "p", "bay", apply=True, **flags) == preview | {
            "applied": True
        }
        assert src.read_bytes() == original
        with opened(root, "ru") as gm:
            assert names(gm, "Мира") == (
                (False, True, True) if with_cards else (True, True, False)
            )
            assert "Иная" not in view(gm)["npcs"]
            assert ("Лоцман" in str(view(gm)["npcs"])) == with_cards


@pytest.mark.parametrize(
    "lang,phrase,reply",
    [
        ("ru", "Меня зовут Лея.", "Ты называешь своё имя."),
        ("en", "My name is Лея.", "You introduce yourself."),
        ("ja", "私の名前はЛеяです。", "あなたは自己紹介した。"),
        ("zh", "我叫Лея。", "你介绍了自己。"),
    ],
)
def test_scene_introductions(tmp_path, lang, phrase, reply):
    restore(tmp_path, [])
    with opened(tmp_path, lang) as gm:
        records(gm, "НПС Лея: облик: синий шарф; профессия: картограф")
        gm.gm_npc("bay", "Ren", place="Hill")
        records(gm, "Introduction Ren: -")
        gm.gm_mode("bay", "narrated")
        original = gm.gm_story
        gm.gm_story = lambda key: json.dumps(
            json.loads(original(key)) | {"filler": "q" * 17000}
        )
        scene(gm, "Лея смотрит на мост.\nChoices: " + phrase, "Iris")
        assert names(gm, "Лея") == (False, False, False)
        prompt = str(gm.ctx.llm.chat_json.call_args)
        assert (
            "filler" not in prompt
            and "meetings" in prompt
            and "картограф" not in prompt
        )
        assert "синий шарф" in prompt
        scene(gm, phrase, "Iris")
        assert names(gm, "Лея") == (True, False, False)
        scene(gm, reply, "Kai")
        assert names(gm, "Лея") == (True, True, False)
        assert names(gm, "Ren") == (False, False, False)
        gm.rewind("bay", view(gm)["revision"], steps=1)
        assert names(gm, "Лея") == (True, False, False)


def style(gm, who, op, **kw):
    return gm.panel_action(
        "bay", view(gm)["revision"], "edit", dict(op=op, hero=who, **kw)
    )


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_contact_remembers_visible_hero_only(tmp_path, lang):
    restore(tmp_path, [])
    with opened(tmp_path, lang) as gm:
        gm.gm_npc("bay", "Ada")
        gm.gm_npc("bay", "Ren", place="Hill")
        style(gm, "Iris", "racefield", field="волосы", value="silver braid")
        style(gm, "Kai", "racefield", field="волосы", value="dark curls")
        gm.gm_mode("bay", "narrated")
        scene(gm, "Fog.", "Iris")
        old = view(gm)
        assert "_seen_looks" not in old
        assert old["simulation"]["remembered_looks"]["Ada"]["hair"] == "silver braid"
        assert "Ren" not in old["simulation"]["remembered_looks"]
        assert not view(gm, "Kai")["simulation"]["remembered_looks"]
        scene(gm, "Clouds.", "Kai")
        assert "silver braid" not in str(gm.ctx.llm.chat_json.call_args)
        style(gm, "Iris", "nails", look="контрастный")
        style(gm, "Iris", "makeup", look="вечерний")
        style(gm, "Iris", "racefield", field="волосы", value="ponytail")
        scene(gm, "The bell rings.", "Iris")
        call = str(gm.ctx.llm.chat_json.call_args)
        assert (
            "silver braid" in call and "ponytail" in call and "dark curls" not in call
        )
        current = view(gm)
        row = current["simulation"]["remembered_looks"]["Ada"]
        assert (
            row["hair"] == "ponytail"
            and "графит" in row["nails"]
            and "слива" in row["makeup"]
        )
        assert "графит" in current["narration"]
    with opened(tmp_path, lang) as gm:
        assert (
            view(gm, "Kai")["simulation"]["remembered_looks"]["Ada"]["hair"]
            == "dark curls"
        )
        scene(gm, "Rain.", "Iris")
        assert "графит" not in view(gm)["narration"]
        gm.rewind("bay", view(gm)["revision"], steps=2)
        assert (
            view(gm)["simulation"]["remembered_looks"]["Ada"]["hair"] == "silver braid"
        )


def test_npc_appearance_import_needs_facts_and_cards(tmp_path):
    src = source(
        tmp_path,
        {},
        {
            "видели": {
                "Мира": {
                    "Iris": {
                        "волосы": "braid",
                        "ногти": "silver",
                        "private": "discard",
                    },
                    "Sam": {"волосы": "skip"},
                }
            }
        },
    )
    for cards, facts in [(True, True), (True, False), (False, True), (False, False)]:
        root = tmp_path / f"{cards}{facts}"
        root.mkdir()
        transfer(
            src,
            root / "game.db",
            "p",
            "bay",
            apply=True,
            with_characters=cards,
            with_facts=facts,
        )
        with opened(root) as gm:
            assert view(gm)["simulation"]["remembered_looks"] == (
                {"Мира": {"hair": "braid", "nails": "silver"}}
                if cards and facts
                else {}
            )
            assert not view(gm, "Kai")["simulation"]["remembered_looks"]
            assert "discard" not in str(gm._read("bay"))
            assert "skip" not in str(gm._read("bay"))


def test_heard_entry_on_existing_card(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        gm.gm_npc("bay", "Ada")
        records(gm, "Знакомство Ada: слышала")
        assert names(gm, "Ada") == (False, False, True)


@pytest.mark.parametrize(
    "body",
    [
        "What if my name is Lea?",
        "I am not Lea.",
        "Она не представилась.",
        "Tomorrow, call me Lea.",
        "My name is Leanne.",
        "「静かだ」 選択肢：私の名前はLeaです。",
        "“Hello!” Choices: My name is Lea.",
    ],
)
def test_choices_are_not_introductions(tmp_path, body):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        records(gm, "NPC Lea: age: 32")
        gm.gm_mode("bay", "narrated")
        scene(gm, body, "Iris")
        assert names(gm) == (False, False, False)
