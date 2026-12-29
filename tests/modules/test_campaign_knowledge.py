"""Exercise personal knowledge and ties through imported parties and player turns."""

import json
import sqlite3
from contextlib import closing

import pytest
from test_campaign_employment import act, legacy, opened, restore, view

from ely.world_chat import describe_person
from tools.import_campaign import transfer


def fixture(tmp_path, **patch):
    fact = {"факт": "Broken beacon", "источник": "Pier log", "уверенность": 3, "день": 1, "unused": "omit me"}
    tie = {"с кем": "Bo", "кем": "друг", "тепло": 2, "день": 1, "unused": "omit me"}
    world = {"знает": {"Jo": [fact]}, "связи": {"Iris": {"Jo": [tie]}}} | patch
    src = legacy(tmp_path, [], world=world, minute=1438)
    with closing(sqlite3.connect(src)) as db, db:
        db.execute("CREATE TABLE gm_npcs(party_key,name,place,bond)")
        db.executemany("INSERT INTO gm_npcs VALUES('p',?,?,?)", [
            ("Jo", "Dock", ""), ("Bo", "Dock", "сестра"), ("Kim", "Dock", ""),
        ])
    return src


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_personal_knowledge_crosses_midnight_only_along_ties(tmp_path, lang):
    src = fixture(tmp_path)
    db = tmp_path / "game.db"
    raw = src.read_bytes()
    opts = {"with_knowledge": True}
    counts = transfer(src, db, "p", "bay", **opts)
    assert not db.exists() and counts["npc_knowledge"] == counts["social_links"] == 1
    assert "beacon" not in str(counts) and "Pier log" not in str(counts)
    assert transfer(src, db, "p", "bay", **opts, apply=True) == counts | {"applied": True}
    assert src.read_bytes() == raw
    with opened(tmp_path, lang) as gm:
        s = view(gm)
        assert "omit me" not in str(s)
        assert s["simulation"]["ties"]["Bo"][0]["с кем"] == "Jo"
        assert view(gm, "Kai")["simulation"]["ties"] == {}
        assert "Broken beacon" in str(json.loads(gm.gm_story("bay"))["simulation"]["witnesses"])
        assert "Pier log" in describe_person(gm.panel_view(s, s), {}, "Jo")
        assert set(act(gm, "wait 1m")["simulation"]["knowledge"]) == {"Jo"}
    with opened(tmp_path, lang) as gm:
        state = act(gm, "wait 1m", "Kai")
        heard = state["simulation"]["knowledge"]
        assert set(heard) == {"Jo", "Bo"}
        assert heard["Bo"][0]["уверенность"] == 2 and heard["Bo"][0]["день"] == 2
        assert "Jo" in heard["Bo"][0]["источник"]
        assert "Broken beacon" in heard["Bo"][0]["факт"]
        assert "Bo" in state["last"] and "Broken beacon" in state["last"]
        assert "Broken beacon" not in act(gm, "wait 1m")["last"]
        gm.rewind("bay", view(gm)["revision"], steps=2)
        assert set(view(gm)["simulation"]["knowledge"]) == {"Jo"}
        assert act(gm, "wait 1m")["simulation"]["knowledge"] == heard


@pytest.mark.parametrize("patch", [
    {"знает": {"Jo": [{"факт": "x", "уверенность": True}]}},
    {"знает": {"Jo": [{"факт": "x", "уверенность": 4}]}},
    {"знает": {"Jo": [{"факт": "x", "день": -1}]}},
    {"знает": {"Unknown": [{"факт": "x"}]}},
    {"знает": {"Jo": [{"факт": str(n)} for n in range(9)]}},
    {"связи": {"Iris": {"Jo": [{"с кем": "Jo", "кем": "друг"}]}}},
    {"связи": {"Iris": {"Jo": [{"с кем": "Bo", "кем": "друг", "тепло": 4}]}}},
    {"связи": {"Iris": {"Jo": [{"с кем": "No", "кем": "друг"}]}}},
    {"связи": {"Unknown": {"Jo": []}}},
    {"связи": {"Iris": {"Jo": [1]}}},
])
def test_personal_knowledge_opt_in_verifies_structure_before_write(tmp_path, patch):
    src = fixture(tmp_path, **patch)
    db = tmp_path / "game.db"
    with pytest.raises(ValueError):
        transfer(src, db, "p", "bay", with_knowledge=True, apply=True)
    assert not db.exists()
    counts = transfer(src, db, "p", "bay", with_facts=True, with_characters=True, apply=True)
    assert counts["npc_knowledge"] == counts["social_links"] == 0
    with opened(tmp_path) as gm:
        assert "Broken beacon" not in str(view(gm))


def test_personal_knowledge_directed_links_and_people_cleanup(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        gm.panel_action("bay", 0, "people_mode", {"value": "town"})
        a, b, c = list(view(gm)["npcs"])[:3]
        act(gm, f"npc_link {a}|{b}|boss", "Kai")
        s = act(gm, f"npc_learn {c}|Notebook|3|Blue key")
        assert not s["simulation"]["ties"]
        assert set(view(gm, "Kai")["simulation"]["ties"]) == {a}
        gm.panel_action("bay", s["revision"], "people_drop", {})
        assert set(view(gm)["npcs"]) == {a, b, c}
        gm.panel_action("bay", view(gm)["revision"], "edit", {"op": "rename", "hero": "Kai", "first": "Lee"})
        assert set(view(gm, "Lee")["simulation"]["ties"]) == {a}
        act(gm, f"npc_unlink {a}|{b}", reject=True)
        assert not act(gm, f"npc_unlink {a}|{b}", "Lee")["simulation"]["ties"]


@pytest.mark.parametrize("lang,phrase", [
    ("en", "Jo knows: Blue key"), ("ru", "Jo знает: Blue key"),
    ("ja", "Joが知っている：Blue key"), ("zh", "Jo知道：Blue key"),
])
def test_personal_knowledge_bounded_records_and_spoken_turn(tmp_path, lang, phrase):
    restore(tmp_path, [])
    with opened(tmp_path, lang) as gm:
        gm.gm_npc("bay", "Jo")
        gm.gm_npc("bay", "Bo")
        before = view(gm)
        after = json.loads(gm.play("bay", phrase, before["revision"], hero="Iris"))
        assert after["simulation"]["knowledge"]["Jo"][0]["факт"] == "Blue key"
        assert after["simulation"]["minutes"] == before["simulation"]["minutes"]
        act(gm, "npc_learn Jo|Elsewhere|2|Blue key!", reject=True)
        for i in range(8):
            s = act(gm, f"npc_learn Jo|Pier|1|Gate {i}")
        assert [r["факт"] for r in s["simulation"]["knowledge"]["Jo"]] == [f"Gate {i}" for i in range(8)]
        act(gm, "npc_link Jo|Bo|rival")
        next_day = act(gm, "wait 12")
        assert set(next_day["simulation"]["knowledge"]) == {"Jo"}
        assert "Jo" in next_day["last"] and "Bo" in next_day["last"]
        act(gm, "npc_unlink Bo|Jo")
        act(gm, "npc_forget Jo|9", reject=True)
        s = act(gm, "npc_forget Jo|1")
        assert s["simulation"]["knowledge"]["Jo"][0]["факт"] == "Gate 1"
        assert "knowledge" in json.loads(gm.gm_npcs("bay"))["Jo"]
        gm.panel_action("bay", s["revision"], "system_toggle", {"name": "reputation"})
        paused = view(gm)
        assert "npc_link" not in paused["actions"] and not paused["simulation"]["knowledge"]
        act(gm, "npc_learn Jo|Pier|3|Changed", reject=True)


def test_delete_cast_member_does_not_resurrect_knowledge(tmp_path):
    src = fixture(tmp_path)
    transfer(src, tmp_path / "game.db", "p", "bay", with_knowledge=True, apply=True)
    with opened(tmp_path) as gm:
        act(gm, "npc_link Kim|Jo|friend", "Kai")
        gm.panel_action("bay", view(gm)["revision"], "edit", {"op": "npc", "delete": 1, "name": "Jo"})
        gm.gm_npc("bay", "Jo")
        assert not view(gm)["simulation"]["knowledge"]
        for who in ("Iris", "Kai"):
            assert not view(gm, who)["simulation"]["ties"]


@pytest.mark.parametrize("verb", ["keep_word", "break_word"])
def test_recipient_remembers_result_without_duplicate_card_entries(tmp_path, verb):
    restore(tmp_path, [])
    with opened(tmp_path, "ru") as gm:
        gm.gm_npc("bay", "Jo")
        gm.gm_npc("bay", "Bo")
        act(gm, "npc_link Jo|Bo|friend")
        act(gm, "pledge 0|Jo|Find the compass")
        s = act(gm, verb + " 1")
        assert s["simulation"]["knowledge"]["Jo"][0]["уверенность"] == 2
        assert describe_person(gm.panel_view(s, s), {}, "Jo").count("Find the compass") == 1
        day = act(gm, "wait 12")
        assert day["simulation"]["knowledge"]["Bo"][0]["уверенность"] == 1
        s = act(gm, "npc_forget Jo|1")
        assert "Find the compass" not in str(s["npcs"]["Jo"])
        assert "Jo" not in act(gm, "wait 24")["simulation"]["knowledge"]


def test_hearsay_does_not_return_or_leak_to_another_scene(tmp_path):
    src = fixture(tmp_path)
    transfer(src, tmp_path / "game.db", "p", "bay", with_knowledge=True, apply=True)
    with opened(tmp_path) as gm:
        act(gm, "wait 2m")
        heard = act(gm, "wait 24")["simulation"]["knowledge"]
        assert len(heard["Jo"]) == len(heard["Bo"]) == 1
        assert heard["Bo"][0]["источник"] == "слухи от Jo"
        gm.gm_npc("bay", "Jo", place="Hill")
        story = json.loads(gm.gm_story("bay"))["simulation"]
        assert set(story["witnesses"]) == {"Bo"}
        assert "knowledge" not in story and "Pier log" not in str(story)
        assert "Hearsay" in describe_person(gm.panel_view(view(gm), view(gm)), {}, "Bo")


def test_routine_facts_ambiguous_names_and_non_latin_text(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path, "zh") as gm:
        for who in ("Jo Lake", "Jo Stone", "Bo"):
            gm.gm_npc("bay", who)
        act(gm, "npc_link Jo|Bo|friend", reject=True)
        act(gm, "npc_learn Jo|Log|3|课程", reject=True)
        act(gm, "npc_link Jo Lake|Bo|colleague")
        for fact in ("工作", "照片"):
            act(gm, "npc_learn Jo Lake|Log|3|" + fact)
        s = act(gm, "wait 12")
        assert len(s["simulation"]["knowledge"]["Jo Lake"]) == 2
        assert "Bo" not in s["simulation"]["knowledge"]
