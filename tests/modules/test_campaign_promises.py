"""Exercise promises independently of reciprocal favours in saved parties."""

import json
import sqlite3
from contextlib import closing

import pytest
from test_campaign_employment import act, legacy, opened, restore, view

from tools.import_campaign import transfer


def pledged(who="Iris", what="Light the beacon", recipient="Kai", due=1445, status="живёт"):
    return {"кто": who, "что": what, "кому": recipient, "до": due, "статус": status}


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_due_word_stays_live_across_midnight_and_rewind(tmp_path, lang):
    world = {"обещания": [pledged() | {"private": "omit"}, pledged("Kai", "Return", "Iris", 100, "нарушено")],
             "вес слова": {"Iris": 0, "Kai": 35}}
    src = legacy(tmp_path, [], minute=1430, world=world)
    original = src.read_bytes()
    db = tmp_path / "game.db"
    preview = transfer(src, db, "p", "bay", with_promises=True)
    assert preview["pledges"] == 2 and preview["word_scores"] == 2 and preview["favors"] == 0
    assert "beacon" not in str(preview) and not db.exists()
    assert transfer(src, db, "p", "bay", with_promises=True, apply=True) == preview | {"applied": True}
    assert src.read_bytes() == original
    with opened(tmp_path, lang) as gm:
        s = view(gm)
        row = s["simulation"]["pledges"][0]
        assert row["до"] == 1445 and "private" not in row
        assert s["simulation"]["word_scores"]["Iris"] == 0
        assert "beacon" in s["calendar_card"]["вопрос"]
        assert s["simulation"]["datebook"]["next_event"]["at"] == 1445
        command = "keep_word " + str(row["id"])
        act(gm, command, "Kai", reject=True)
        before = act(gm, "wait 14m", "Kai")
        assert "beacon" not in before["last"]
    with opened(tmp_path, lang) as gm:
        s = act(gm, "wait 1m", "Kai")
        assert s["last"].count("beacon") == 1
        assert s["simulation"]["pledges"][0]["статус"] == "живёт"
        assert s["simulation"]["word_scores"]["Iris"] == 0
        assert "beacon" not in act(gm, "wait 1m")["last"]
        assert "beacon" in str(json.loads(gm.gm_story("bay"))["simulation"]["pledges"])
        kept = act(gm, command)
        assert kept["simulation"]["word_scores"] == {"Iris": 10, "Kai": 35}
        assert kept["simulation"]["pledges"][0]["статус"] == "сдержано"
        act(gm, command, reject=True)
        gm.rewind("bay", kept["revision"], steps=1)
        broken = act(gm, "break_word " + str(row["id"]))
        assert broken["simulation"]["word_scores"]["Iris"] == 0
        assert broken["simulation"]["pledges"][0]["статус"] == "нарушено"


def test_word_actor_npc_memory_and_obligation_are_independent(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        act(gm, "meet Jo|Map")
        baseline = act(gm, "promise Jo|Return the boat")
        initial = act(gm, "pledge 45|Jo|Return the boat")
        assert initial["simulation"]["minutes"] == baseline["simulation"]["minutes"]
        act(gm, "pledge 0||Return the boat", reject=True)
        second = act(gm, "npc_pledge 0|Jo|Return the boat")
        a, b = second["simulation"]["pledges"]
        assert b["кому"] == "Iris" and b["до"] == 0 and b["кто"] == "Jo"
        act(gm, "npc_pledge 0|Kai|Go", reject=True)
        act(gm, "keep_word " + str(a["id"]), "Kai", reject=True)
        act(gm, "break_word " + str(b["id"]), "Kai", reject=True)
        done = act(gm, "keep_word " + str(a["id"]))
        assert "Return the boat" in str(done["npcs"]["Jo"]["facts"])
        assert done["npcs"]["Jo"]["trust"] == 0
        final = act(gm, "break_word " + str(b["id"]))
        assert final["simulation"]["word_scores"] == {"Iris": 60, "Jo": 35}
        assert len(final["simulation"]["promises"]) == 1
        settled = act(gm, "fulfill Jo|Return the boat")
        assert settled["npcs"]["Jo"]["trust"] == 1 and not settled["simulation"]["promises"]
        assert settled["simulation"]["word_scores"] == final["simulation"]["word_scores"]


@pytest.mark.parametrize("bad", [
    {"обещания": [pledged(due=True)]}, {"обещания": [pledged(status="new")]},
    {"обещания": [pledged(what="")]}, {"обещания": [pledged()] * 21},
    {"вес слова": {"Kai": False}}, {"вес слова": {"Kai": 101}},
    {"долги": [{"кто": "Jo", "кому": "Kai", "что": "Pass", "день": 1}]},
])
def test_word_import_is_explicit_and_atomic(tmp_path, bad):
    src = legacy(tmp_path, [], world=bad)
    db = tmp_path / "game.db"
    with pytest.raises(ValueError):
        transfer(src, db, "p", "bay", apply=True, with_promises=True)
    assert not db.exists()
    transfer(src, db, "p", "bay", apply=True)
    with opened(tmp_path) as gm:
        sim = view(gm)["simulation"]
        assert not sim["promises"] and not sim["pledges"] and not sim["word_scores"]


def test_old_favor_belongs_to_the_selected_hero(tmp_path):
    debt = {"кто": "Jo", "кому": "героиня", "герой": "Kai", "что": "Guide", "день": 1, "memo": "omit"}
    src = legacy(tmp_path, [], world={"долги": [debt]})
    with closing(sqlite3.connect(src)) as db, db:
        db.execute("CREATE TABLE gm_npcs(party_key,name,place)")
        db.execute("INSERT INTO gm_npcs VALUES('p','Jo','Dock')")
    assert transfer(src, tmp_path / "game.db", "p", "bay", apply=True, with_promises=True)["favors"] == 1
    with opened(tmp_path) as gm:
        assert "memo" not in view(gm)["simulation"]["promises"][0]
        act(gm, "fulfill Jo|Guide", reject=True)
        assert not act(gm, "fulfill Jo|Guide", "Kai")["simulation"]["promises"]


@pytest.mark.parametrize("lang,give,keep,fail", [
    ("en", "I promise to light the beacon", "I kept my word", "I broke my word"),
    ("ru", "Обещаю зажечь маяк", "Я сдержала слово", "Я нарушила обещание"),
    ("ja", "灯台を灯すと約束する", "約束を守った", "約束を破った"),
    ("zh", "我承诺点亮灯塔", "我履行了承诺", "我违背了承诺"),
])
def test_word_spoken_without_a_model(tmp_path, lang, give, keep, fail):
    restore(tmp_path, [])
    with opened(tmp_path, lang) as gm:
        def say(phrase):
            a = view(gm)
            result = json.loads(gm.play("bay", phrase, a["revision"], hero="Iris"))
            assert result.get("revision") == a["revision"] + 1, result.get("error")
            return view(gm)["simulation"]

        assert len(say(give)["pledges"]) == 1
        assert say(keep)["word_scores"]["Iris"] == 60
        say(give)
        assert say(fail)["word_scores"]["Iris"] == 45
        say(give)
        act(gm, "pledge 0||Lunch")
        before = view(gm)
        assert json.loads(gm.play("bay", keep, before["revision"], hero="Iris")).get("error")
        assert view(gm) == before
        assert say(keep + ": Lunch")["pledges"][-1]["статус"] == "сдержано"
        before = view(gm)
        gm.panel_action("bay", before["revision"], "system_toggle", {"name": "favors"})
        assert "pledge" not in view(gm)["actions"]
        assert not view(gm)["simulation"]["pledges"]
        act(gm, "pledge 30||Mail", reject=True)


def test_word_rename_preserves_speaker_addressee_and_score(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        act(gm, "pledge 0||Start", "Kai")
        act(gm, "keep_word 1", "Kai")
        act(gm, "pledge 0|Kai|Meet at noon")
        s = act(gm, "pledge 20|Iris|Bring a lamp", "Kai")
        gm.panel_action("bay", s["revision"], "edit", {"op": "rename", "hero": "Kai", "first": "Lee"})
        renamed = view(gm, "Lee")
        assert renamed["simulation"]["word_scores"] == {"Lee": 60}
        assert renamed["simulation"]["pledges"][1]["кому"] == "Lee"
        sheet = gm.panel_view(renamed, renamed)["hero_details"]
        assert "Bring a lamp" in str(sheet["state"]) and "60/100" in str(sheet["state"])
        assert act(gm, "keep_word 3", "Lee")["simulation"]["word_scores"] == {"Lee": 70}


def test_word_cast_cleanup_keeps_participants(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        gm.panel_action("bay", 0, "people_mode", {"value": "town"})
        cast = list(view(gm)["npcs"])
        assert len(cast) > 2
        act(gm, "pledge 0|" + cast[0] + "|Meet again")
        s = act(gm, "npc_pledge 0|" + cast[1] + "|Follow")
        gm.panel_action("bay", s["revision"], "people_drop", {})
        assert set(view(gm)["npcs"]) == set(cast[:2])


def test_word_limit_keeps_active_and_capped_score(tmp_path):
    rows = [pledged(what=str(i)) for i in range(20)]
    src = legacy(tmp_path, [], world={"обещания": rows, "вес слова": {"Iris": 99}})
    transfer(src, tmp_path / "game.db", "p", "bay", with_promises=True, apply=True)
    with opened(tmp_path) as gm:
        act(gm, "pledge 0||Too many", reject=True)
        act(gm, "keep_word 12")
        sim = act(gm, "pledge 0||New")["simulation"]
        assert sim["word_scores"]["Iris"] == 100
        assert [p["id"] for p in sim["pledges"]] == [i for i in range(1, 22) if i != 12]
        act(gm, "break_word 12", reject=True)
