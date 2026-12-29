"""Guided character creation across conversations, saves and Telegram callbacks."""

import json
import re
from types import SimpleNamespace

import pytest

from ely.conversation import campaign
from ely.core.scope import reset_scope, set_scope
from ely.core.store import Store
from ely.i18n import pack
from plugins.gm.plugin import GameMaster


def open_game(path, lang="en"):
    game = GameMaster()
    game.setup(SimpleNamespace(store=Store(path), cfg=SimpleNamespace(locale=lang)))
    return game


@pytest.fixture
def gm(tmp_path):
    game = open_game(tmp_path / "test.db")
    try:
        yield game
    finally:
        game.db.close()


def send(game, message, lang="en", menu=None):
    return campaign(game, message, pack(lang)["game"], menu=menu)


def action(page, verb="answer"):
    match = re.search(r"/gm (" + verb + r" \S+ [a-z0-9]+)", page)
    assert match, page
    return match[1]


def test_original_party_query_and_sheet_do_not_mutate_the_world(gm):
    table = gm.for_campaign("ship")
    assert json.loads(table.gm_party()) == {"error": "missing"}
    assert not gm._read("ship")
    table.gm_party("Night boat", "Mystery")
    before = gm._read("ship")
    state = json.loads(table.gm_party())
    assert state["title"] == "Night boat"
    assert not any(
        state[k] for k in ("name", "hero", "role", "last", "acting_hero", "actions")
    )
    assert json.loads(gm.gm_sheet_show("ship")) == {"error": "missing"}
    profile = json.loads(table.gm_sheet())
    assert profile["heroes"] == []
    assert len(profile["questions"]) == 5 and "name" in profile["questions"][0].lower()
    assert gm._read("ship") == before


@pytest.mark.parametrize(
    ("lang", "strong", "weak"),
    [
        ("ru", "ловкость", "нрав"),
        ("en", "Agility", "Spirit"),
        ("ja", "敏捷", "精神"),
        ("zh", "敏捷", "精神"),
    ],
)
def test_chat_creates_one_sheet_after_restart(tmp_path, lang, strong, weak):
    path = tmp_path / "sheet.db"
    game = open_game(path, lang)
    page = send(game, "party boat | Ship | Mystery", lang)
    labels = pack(lang)["game"]
    try:
        before = game._read("boat")
        assert before and before["awaiting_hero"]
        assert json.loads(game.gm_list())["parties"][0]["hero"] == ""
        assert "/gm sheet boat" in send(game, "list", lang)
        for i, answer in enumerate(["Sky", "Pilot", strong, weak, "Seeks the beacon"]):
            assert f"{i + 1}/5" in page
            cmd = action(page) + " " + answer
            page = send(game, cmd, lang)
            assert send(game, cmd, lang) == labels["stale"]
            assert game._read("boat") == before
            if i == 1:
                game.db.close()
                game = open_game(path, lang)
                assert send(game, "sheet boat", lang) == page
        assert "Sky" in page and "Pilot" in page and "Seeks the beacon" in page
        save = action(page, "save")
        assert "Sky" in send(game, save, lang)
        assert send(game, save, lang) == labels["stale"]
        s = game._read("boat")
        assert s["turn"] == 1 and not s["awaiting_hero"] and s["name"] == "Sky"
        assert s["traits"]["ловкость"] == 2 and s["traits"]["дух"] == -1
        assert s["backstory"] == "Seeks the beacon"
        game.rewind("boat", 1)
        assert game._read("boat")["awaiting_hero"]
        assert send(game, save, lang) == labels["stale"]
    finally:
        game.db.close()


def test_existing_party_is_playable_and_second_sheet_preserves_first(gm):
    send(gm, "new bay | Sea | Find land | Iris")
    before = gm._read("bay")
    page = send(gm, "sheet bay | P2")
    for answer in ("Kit", "Sailor", "body", "mind", "Looking for a compass"):
        page = send(gm, action(page) + " " + answer)
    send(gm, action(page, "save"))
    s = gm._read("bay")
    assert s["name"] == before["name"] and s["bag"] == before["bag"]
    assert s["heroes"]["Kit"]["player"] == "P2"
    assert s["heroes"]["Kit"]["traits"]["тело"] == 2
    assert "Kit" in send(gm, "party bay")
    assert gm._read("bay") == s


def test_back_cancel_and_invalid_answers_do_not_advance(gm):
    page = send(gm, "party west | West")
    page = send(gm, action(page) + " Mira")
    page = send(gm, action(page) + " Bard")
    for wrong in ("not a trait", "body / mind"):
        send(gm, action(page) + " " + wrong)
        assert send(gm, "sheet west") == page
    page = send(gm, action(page) + " mind")
    send(gm, action(page) + " mind")
    assert send(gm, "sheet west") == page
    previous = send(gm, action(page, "back"))
    assert "3/5" in previous
    send(gm, action(previous, "cancel"))
    assert "1/5" in send(gm, "sheet west")
    assert gm._read("west")["turn"] == 0


def test_two_chats_and_two_campaigns_do_not_share_drafts(gm):
    stale = pack("en")["game"]["stale"]
    page = send(gm, "party east | East")
    other = send(gm, "party west | West")
    command = action(page) + " Aris"
    assert send(gm, command.replace("east", "west")) == stale
    assert send(gm, "sheet west") == other
    token = set_scope("telegram:23")
    try:
        theirs = send(gm, "party east | Harbour")
        assert send(gm, command) == stale
        assert send(gm, "sheet east") == theirs
    finally:
        reset_scope(token)
    assert "2/5" in send(gm, command)
    gm.gm_title("east", "Dawn")
    assert send(gm, action(send(gm, "sheet east")) + " New name").find("2/5") >= 0
    gm.remove_dialogue({"scope": "default", "key": "east"})
    assert "1/5" in send(gm, "sheet east")


def test_returning_player_keeps_sheet_and_equipment_on_rename(gm):
    table = gm.for_campaign("port")
    table.gm_party("Harbour")
    table.gm_create("Pilot", "Sky Grey", "Navigator", "mind", "body", "Old charts")
    table.gm_item("Compass", who="Sky Grey")
    table.gm_damage("Sky Grey", 3)
    table.gm_combat("Sky Grey")
    table.gm_hero("pILOT", "Rose Gold", "Other", 25)
    s = gm._read("port")
    assert s["name"] == "Rose Gold" and not s.get("heroes")
    assert s["hp"] == 7 and s["role"] == "Navigator" and s["backstory"] == "Old charts"
    assert s["traits"]["ум"] == 2 and s["aka"] == "Sky Grey"
    assert "Compass" in s["bag"] and s["initiative"] == ["Rose Gold"]
    table.gm_combat_end()
    table.gm_hero("P2", "Lee")
    table.gm_create("P2", "Finn", "Engineer")
    assert list(gm._read("port")["heroes"]) == ["Finn"]
    before = gm._read("port")
    with pytest.raises(ValueError):
        table.gm_hero("P2", "rose gold")
    assert gm._read("port") == before


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_title_only_party_does_not_inherit_example(tmp_path, lang):
    path = tmp_path / "blank.db"
    gm = open_game(path, lang)
    try:
        example = gm.lines["seeds"].split("|")
        table = gm.for_campaign("pier")
        result = json.loads(table.gm_party("Lakeside", "Quiet"))
        assert result["world"] == "Lakeside"
        assert result["premise"] == ""
        assert not result["chronicle"]
        assert not any(
            value in json.dumps(gm._read("pier"), ensure_ascii=False)
            for value in example[:3]
        )
        table.gm_hero("Player", "Alex", "Courier")
        gm.gm_create("example")
        assert gm._read("example")["premise"] == example[1]
    finally:
        gm.db.close()
    gm = open_game(path, lang)
    try:
        state = gm._read("pier")
        assert state["name"] == "Alex" and not state["awaiting_hero"]
        assert state["tone"] == "Quiet" and state["premise"] == ""
        assert not any(
            value in json.dumps(state, ensure_ascii=False) for value in example[:3]
        )
    finally:
        gm.db.close()
