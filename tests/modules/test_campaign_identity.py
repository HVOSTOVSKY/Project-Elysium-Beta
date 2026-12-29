"""Exercise introductions, merges and refusal through a narrated campaign."""

import json

import pytest
from test_campaign_employment import opened, restore, view
from test_campaign_payers import records
from test_campaign_scene_inventory import scene

CASES = [
    ("ru", "Незнакомец", "Рейн", "Меня зовут Рейн."),
    ("en", "Stranger", "Rain", "My name is Rain."),
    ("ja", "旅人", "レン", "「私の名前はレンです。」"),
    ("zh", "陌生人", "林雨", "我叫林雨。"),
]


@pytest.mark.parametrize("lang,role,real,text", CASES)
@pytest.mark.parametrize(
    "previous,expected", [(None, -10), (4, -10), (-24, -24), (10, 10)]
)
def test_reveal_preserves_contact_and_rewinds(
    tmp_path, lang, role, real, text, previous, expected
):
    restore(tmp_path, [])
    with opened(tmp_path, lang) as gm:
        gm.gm_npc("bay", role, who="pilot", voice="quiet", attitude=-10)
        records(gm, f"Introduction {role}: reset\nMemory {role}: Returned the compass")
        if previous is not None:
            gm.gm_npc("bay", real, who="captain", attitude=previous, notes="old friend")
        gm.gm_mode("bay", "narrated")
        before = json.loads(gm.gm_npcs("bay"))
        scene(gm, text, "Iris")
        cast = json.loads(gm.gm_npcs("bay"))
        assert set(cast) == {real}
        person = cast[real]
        assert person["attitude_points"] == expected
        assert person["voice"] == "quiet"
        assert person["role"] == ("pilot" if previous is None else "captain")
        assert person["memories"] == before[role]["memories"]
        assert person.get("meeting", {}).get("hero_knows", True)
        if previous is None:
            assert not person["meeting"]["npc_knows"]
        else:
            assert person["notes"] == "old friend"
        assert real in view(gm)["simulation"]["nearby"]
    with opened(tmp_path, lang) as gm:
        assert json.loads(gm.gm_npcs("bay")) == cast
        gm.rewind("bay", view(gm)["revision"], steps=1)
        assert json.loads(gm.gm_npcs("bay")) == before


@pytest.mark.parametrize(
    "text,other",
    [
        ("Меня зовут Рейн.", "Бармен"),
        ("Сели.\nВарианты: Меня зовут Рейн.", ""),
        ("Меня зовут Iris.", ""),
        ("Если меня зовут Рейн, то что?", ""),
        ("Меня зовут Рейн. Меня зовут Дима.", ""),
        ("Меня зовут Рейн.", "Рейн Орлов|Рейн Белов"),
        ("В письме написано: «Меня зовут Рейн».", ""),
        ("Лея говорит: «Меня зовут Лея».", "Лея"),
        ("Я — Страж.", ""),
        ("Ты представилась Ириной.", ""),
    ],
)
def test_ambiguous_or_unconfirmed_name(tmp_path, text, other):
    restore(tmp_path, [])
    with opened(tmp_path, "ru") as gm:
        gm.gm_npc("bay", "Незнакомец", attitude=-10)
        for name in filter(None, other.split("|")):
            gm.gm_npc("bay", name, attitude=4)
        gm.gm_mode("bay", "narrated")
        before = json.loads(gm.gm_npcs("bay"))
        scene(gm, text, "Iris")
        assert {
            k: v["attitude_points"] for k, v in json.loads(gm.gm_npcs("bay")).items()
        } == {k: v["attitude_points"] for k, v in before.items()}


def test_same_turn_score_by_role_then_by_name(tmp_path):
    from test_campaign_attitudes import change, play

    restore(tmp_path, [])
    with opened(tmp_path, "en") as gm:
        gm.gm_npc("bay", "Stranger")
        gm.gm_mode("bay", "narrated")
        play(gm, [change(who="Stranger")], "My name is Rain.")
        assert json.loads(gm.gm_npcs("bay"))["Rain"]["attitude_points"] == 15
        play(gm, [change(who="Rain")], "Rain is here.")
        assert json.loads(gm.gm_npcs("bay"))["Rain"]["attitude_points"] == 15


def test_move_only_references_not_prose_or_previous_turns():
    from plugins.gm import contact_identity, knowledge

    old, new = "Stranger", "Rain"
    history = [{"action": "Stranger", "text": "Stranger", "actor": "Kai"}]
    hero = {
        "name": "Kai",
        "known_by": [old, new],
        "kinship": {old: "friend"},
        "_seen_looks": {old: {"day": 1}},
        "inbox": [{"от": old, "текст": old}],
        "outbox": {new: {"due": 10}, old: {"due": 9, "following": [{"due": 15}]}},
    }
    facts = {old: [{"факт": "Map"}], new: [{"факт": "Compass"}]}
    graph = {
        old: [{"с кем": new, "кем": "друг"}, {"с кем": "Bo", "кем": "босс"}],
        "Bo": [{"с кем": old, "кем": "коллега"}],
    }
    state = {
        "name": "Iris",
        "heroes": {"Kai": hero},
        "location": "Dock",
        "npcs": {k: {"location": "Dock", "trust": 0} for k in (old, new, "Bo")},
        "company": {"names": [old, "Bo", new], "place": "Dock"},
        "history": history,
        "seen": {old: {"at": 1}},
        "visits": [{"name": old}],
        "rumors": [
            {
                "subject": old,
                "about": [old],
                "text": old,
                "heard": [old, new],
                "reactions": {old: 1},
            }
        ],
        "appointments": [{"who": old, "what": old}],
        "relations": {old: 1},
        "ledger": {
            knowledge.FACTS: facts,
            knowledge.TIES: {"Kai": graph},
            knowledge.FRESH: [{"кто": old}],
            "эпизод": {"участники": [old, new]},
            "долги": [{"кто": old, "кому": old, "что": old}],
            "обещания": [{"кому": old}],
        },
    }
    contact_identity.reveal(state, "My name is Rain.")
    assert set(state["npcs"]) == {new, "Bo"}
    assert state["company"]["names"] == [new, "Bo"]
    assert state["seen"] == {new: {"at": 1}} and state["visits"] == [{"name": new}]
    assert state["relations"] == {new: 1} and hero["kinship"] == {new: "friend"}
    assert hero["_seen_looks"] == {new: {"day": 1}} and hero["known_by"] == [new]
    assert hero["inbox"] == [{"от": new, "текст": old}]
    assert hero["outbox"] == {new: {"due": 9, "following": [{"due": 10}, {"due": 15}]}}
    assert state["appointments"] == [{"who": new, "what": old}]
    assert state["rumors"] == [
        {
            "subject": new,
            "about": [new],
            "text": old,
            "heard": [new],
            "reactions": {new: 1},
        }
    ]
    assert state["history"] == [{"action": old, "text": old, "actor": "Kai"}]
    assert set(facts) == {new} and {row["факт"] for row in facts[new]} == {
        "Map",
        "Compass",
    }
    assert state["ledger"][knowledge.FRESH] == [{"кто": new}]
    assert graph == {
        new: [{"с кем": "Bo", "кем": "босс"}],
        "Bo": [{"с кем": new, "кем": "коллега"}],
    }
    assert state["ledger"]["эпизод"]["участники"] == [new]
    assert state["ledger"]["долги"] == [{"кто": new, "кому": new, "что": old}]
    assert state["ledger"]["обещания"] == [{"кому": new}]


@pytest.mark.parametrize(
    "lang,proposal,reply,new",
    [
        ("ru", "Я буду звать тебя Черно.", "Черно. Мне нравится.", "Черно"),
        ("en", "I'll call you Echo.", "Echo suits me.", "Echo"),
        ("ja", "あなたをレンと呼ぶ。", "レンでいい。", "レン"),
        ("zh", "以后我叫你小雨。", "小雨，好。", "小雨"),
        ("ru", "Я буду звать тебя Черно.", "Не зови меня Черно.", ""),
        ("ru", "Я буду звать тебя Черно.", "Он кивает. Варианты: Черно.", ""),
        ("en", "I'll call you Echo.", "Don't call me Echo.", ""),
        ("ru", "Я буду звать тебя Черно.", "Может быть, Черно?", ""),
        ("ru", "Я буду звать тебя Черно.", "Он смолчал.", ""),
        ("en", "I'll call you Iris.", "Iris suits me.", ""),
    ],
)
def test_new_name_requires_acceptance(tmp_path, lang, proposal, reply, new):
    from types import SimpleNamespace
    from unittest.mock import Mock

    restore(tmp_path, [])
    with opened(tmp_path, lang) as gm:
        gm.gm_npc("bay", "Luca", attitude=6)
        gm.ctx.llm = SimpleNamespace(chat_json=Mock(return_value={"narration": reply}))
        gm._resolve_turn(
            "bay", "look", view(gm)["revision"], hero="Iris", player_text=proposal
        )
        assert gm._read("bay")["history"][-1]["action"] == proposal
        people = json.loads(gm.gm_npcs("bay"))
        assert set(people) == {new or "Luca"}
        if new:
            assert people[new]["former_names"] == ["Luca"]
    if new:
        with opened(tmp_path, lang) as gm:
            records(gm, "Contact Luca: +4")
            assert json.loads(gm.gm_npcs("bay"))[new]["attitude_points"] == 10
            gm.gm_npc("bay", "Luca", notes="Found at the pier")
            people = json.loads(gm.gm_npcs("bay"))
            assert set(people) == {new} and people[new]["notes"] == "Found at the pier"


@pytest.mark.parametrize(
    "facts,cards", [(True, True), (True, False), (False, True), (False, False)]
)
def test_previous_names_require_opt_in(tmp_path, facts, cards):
    from test_campaign_activity import source

    from tools.import_campaign import transfer

    src = source(tmp_path, {"прежде": ["Лея", "Мая"]})
    transfer(
        src,
        tmp_path / "game.db",
        "p",
        "bay",
        with_characters=cards,
        with_facts=facts,
        apply=True,
    )
    with opened(tmp_path) as gm:
        assert json.loads(gm.gm_npcs("bay"))["Мира"].get("former_names", []) == (
            ["Лея", "Мая"] if cards and facts else []
        )


@pytest.mark.parametrize(
    "phrase,expected",
    [
        ("Незнакомец представился Рейном.", "Рейн"),
        ("Я — Рейн.", "Рейн"),
        ("Незнакомец назвался Алексеем.", "Алексей"),
        ("Она представилась Марией.", "Мария"),
        ("Он назвался Сергеем.", "Сергей"),
        ("Незнакомец говорит: «Меня зовут Рейн».", "Рейн"),
        ("«Меня зовут Рейн», — сказала Лея.", "Незнакомец"),
        ("«Меня зовут Рейн», — сказала ты.", "Незнакомец"),
        ("My name is Constructor.", "Незнакомец"),
        ("Я — Король.", "Незнакомец"),
        ("我叫你小雨。", "Незнакомец"),
        ("Незнакомец представился другом.", "Незнакомец"),
    ],
)
def test_roles_and_speaker(phrase, expected):
    from plugins.gm import contact_identity

    state = {
        "location": "City",
        "name": "Iris",
        "npcs": {who: {"location": "City"} for who in ("Лея", "Незнакомец")},
    }
    contact_identity.reveal(state, phrase)
    assert set(state["npcs"]) == {expected, "Лея"}


def test_merge_keeps_possessions_and_active_states():
    from plugins.gm import contact_identity

    first = {
        "location": "Dock",
        "inventory": ["Map", "Key"],
        "emotions": [{"text": "Curious", "until": 20}],
    }
    second = {
        "location": "Dock",
        "inventory": ["Rope", "Key"],
        "emotions": [{"text": "Hope", "until": 30}],
    }
    state = {
        "name": "Iris",
        "location": "Dock",
        "npcs": {"Stranger": first, "Rain": second},
    }
    contact_identity.reveal(state, "My name is Rain.")
    assert set(state["npcs"]) == {"Rain"}
    npc = state["npcs"]["Rain"]
    assert sorted(npc["inventory"]) == ["Key", "Map", "Rope"]
    assert [e["text"] for e in npc["emotions"]] == ["Curious", "Hope"]


def test_conflicting_wallets_or_projects_do_not_destroy_a_card():
    from plugins.gm import contact_identity

    for field in ["wallet", "project"]:
        state = {
            "name": "Iris",
            "location": "Dock",
            "npcs": {
                "Stranger": {"location": "Dock", field: 37},
                "Rain": {"location": "Dock", field: 43},
            },
        }
        before = json.dumps(state)
        contact_identity.reveal(state, "My name is Rain.")
        assert json.dumps(state) == before
