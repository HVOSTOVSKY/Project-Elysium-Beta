"""Keep household, workplace and town reports distinct from eyewitness accounts."""

import json

import pytest
from test_campaign_employment import act, legacy, opened, restore, view

from tools.import_campaign import transfer


@pytest.mark.parametrize(("lang", "message"), [
    ("en", "Work rumour: New harbour master"),
    ("ru", "Слух на работе: New harbour master"),
    ("ja", "職場の噂：New harbour master"),
    ("zh", "职场传闻：New harbour master"),
])
def test_two_heroes_share_standing_without_starting_a_broadcast(tmp_path, lang, message):
    restore(tmp_path, [])
    with opened(tmp_path, lang) as gm:
        gm.gm_npc("bay", "Jo")
        before = view(gm)
        res = json.loads(gm.play("bay", message, before["revision"], hero="Kai"))
        assert "error" not in res
        status = view(gm)["simulation"]
        assert status["circles"] == [{"text": "New harbour master", "circle": "work", "day": 1}]
        assert status["standing"] == {"work": -5} and not status["rumors"]
        assert status["minutes"] == before["simulation"]["minutes"]
        act(gm, "rumor_circle work|NEW  harbour master", reject=True)
        act(gm, "rumor_circle home|New harbour master")
        act(gm, "standing home|+110")
        act(gm, "standing town|-115")
        act(gm, "standing work|10")
        scene = json.loads(gm.gm_story("bay"))["simulation"]
        assert scene["standing"] == {"work": 10, "home": 100, "town": -100}
        assert not scene["heard_here"] and not scene["town_talk"]
        assert "New harbour master" not in str(gm.panel_view(view(gm), view(gm))["people"])
    with opened(tmp_path, lang) as gm:
        assert view(gm, "Kai")["simulation"]["standing"] == scene["standing"]
        gm.rewind("bay", view(gm)["revision"], steps=1)
        assert view(gm)["simulation"]["standing"]["work"] == -5
        gm.panel_action("bay", view(gm)["revision"], "system_toggle", {"name": "reputation"})
        assert not view(gm)["simulation"]["circles"] and not view(gm)["simulation"]["standing"]
        act(gm, "standing work|+15", reject=True)
        act(gm, "rumor_circle work|New boss", reject=True)


def test_import_both_generations_once_keep_place_scores_and_bound_history(tmp_path):
    inside = {"круг": "работа", "день": 1, "что": "Missing ferry", "ignore": "private data"}
    world = {"слухи": [inside, {"круг": "дом", "день": 1, "что": "Quiet night"},
                       {"что": "Daylight", "день": 1, "в народе": True}],
             "слухи_кругов": [dict(inside, что="Missing Ferry")],
             "репутация": {"работа": -5, "город": 98, "Pier": 13}}
    src = legacy(tmp_path, [], world=world)
    db = tmp_path / "game.db"
    assert transfer(src, db, "p", "bay")["circle_reports"] == 0
    preview = transfer(src, db, "p", "bay", with_rumors=True)
    assert not db.exists() and "Missing" not in str(preview)
    assert preview["circle_reports"] == 2 and preview["rumors"] == 1
    assert transfer(src, db, "p", "bay", with_rumors=True, apply=True) == preview | {"applied": True}
    with opened(tmp_path) as gm:
        s = view(gm)["simulation"]
        assert s["standing"] == {"work": -5, "town": 98} and s["place_standing"] == {"Pier": 13}
        assert [r["text"] for r in s["circles"]] == ["Missing Ferry", "Quiet night"]
        assert "private data" not in str(gm._read("bay"))
        for i in range(13):
            s = act(gm, f"rumor_circle town|Notice {i}")["simulation"]
        assert len(s["circles"]) == 12 and s["circles"][0]["text"] == "Notice 1"
        assert s["standing"]["town"] == 33 and s["place_standing"]["Pier"] == 13
        assert len(s["rumors"]) == 1 and s["rumors"][0]["text"] == "Daylight"
        talk = json.loads(gm.gm_story("bay"))["simulation"]
        assert talk["circles"] == s["circles"][-3:] and talk["town_talk"] == ["Daylight"]


@pytest.mark.parametrize("bad", [
    {"слухи_кругов": [{}]}, {"слухи_кругов": [{"круг": "дом", "что": 42}]},
    {"слухи_кругов": [{"круг": "дом", "что": "hello!", "день": True}]},
    {"репутация": {"работа": True}}, {"репутация": []},
])
def test_bad_circle_data_rejects_only_explicit_import(tmp_path, bad):
    src = legacy(tmp_path, [], world=bad)
    db = tmp_path / "game.db"
    with pytest.raises(ValueError):
        transfer(src, db, "p", "bay", apply=True, with_rumors=True)
    assert not db.exists()
    transfer(src, db, "p", "bay", apply=True)
    with opened(tmp_path) as gm:
        assert not view(gm)["simulation"]["standing"]


def test_company_includes_only_people_in_the_scene(tmp_path):
    import sqlite3
    from contextlib import closing

    world = {"company": {"place": "Dock", "names": ["Jo", "Bo", "Kim"]},
             "присутствие": {"Bo": {"статус": "ушла"}, "Kim": {"статус": "далеко"}}}
    src = legacy(tmp_path, [], world=world)
    with closing(sqlite3.connect(src)) as db, db:
        db.execute("CREATE TABLE gm_npcs(party_key,name,place)")
        db.executemany("INSERT INTO gm_npcs VALUES('p',?,?)", [
            ("Jo", "Dock"), ("Bo", "Dock"), ("Kim", "Dock"), ("Sol", "Dock"), ("Al", "Hill"),
        ])
    transfer(src, tmp_path / "game.db", "p", "bay", apply=True, with_rumors=True)
    with opened(tmp_path) as gm:
        assert view(gm)["simulation"]["company"] == ["Jo"]
        act(gm, "npc_pledge 0|Bo|Bring tea", reject=True)
        act(gm, "company add|Al", reject=True)
        row, = act(gm, "rumor_local Iris|Dock closed")["simulation"]["rumors"]
        assert row["heard"] == ["Jo"]
        s = act(gm, "company add|Sol")
        assert s["simulation"]["company"] == ["Jo", "Sol"]
        assert json.loads(gm.gm_story("bay"))["simulation"]["company"] == ["Jo", "Sol"]
        act(gm, "company remove|Jo")
        assert view(gm)["simulation"]["company"] == ["Sol"]
        act(gm, "company only|Jo")
        assert view(gm)["simulation"]["company"] == ["Jo"]
        act(gm, "company none")
        assert view(gm)["simulation"]["company"] == []
        act(gm, "rumor_local Iris|Empty dock", reject=True)
    with opened(tmp_path) as gm:
        assert view(gm)["simulation"]["company"] == []
        act(gm, "company auto")
        assert view(gm)["simulation"]["company"] is None
        act(gm, "company only|Sol")
        gm.panel_action("bay", view(gm)["revision"], "edit", {"op": "npc", "delete": 1, "name": "Sol"})
        assert view(gm)["simulation"]["company"] == []
        gm.gm_npc("bay", "Sol")
        assert view(gm)["simulation"]["company"] == []
        act(gm, "travel Hill")
        assert view(gm)["simulation"]["company"] is None
        row = act(gm, "rumor_local Iris|Hill news")["simulation"]["rumors"][-1]
        assert row["heard"] == ["Al"]
