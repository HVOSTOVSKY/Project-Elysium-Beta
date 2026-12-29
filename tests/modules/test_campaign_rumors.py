"""Verify the difference between a public rumour and a restricted report."""

import json
import sqlite3
from contextlib import closing

import pytest
from test_campaign_employment import act, legacy, opened, restore, view

from ely.world_chat import describe_person
from tools.import_campaign import transfer


def copy_party(tmp_path, **patch):
    report = {
        "что": "Missing ferry", "вид": "кража", "день": 1, "знают": ["Jo"], "руки": {"Jo": 0},
        "в народе": False, "о ком": ["Iris"], "extra": "private",
    } | patch
    world = {"слухи": [report], "связи": {"Iris": {
        "Jo": [{"с кем": "Zee", "кем": "друг"}],
        "Bo": [{"с кем": "Zee", "кем": "коллега"}],
        "Al": [{"с кем": "Bo", "кем": "сосед"}],
    }}}
    src = legacy(tmp_path, [], world=world, minute=1439)
    with closing(sqlite3.connect(src)) as db, db:
        db.execute("CREATE TABLE gm_npcs(party_key,name,place)")
        db.executemany("INSERT INTO gm_npcs VALUES('p',?,?)", [
            ("Al", "Inn"), ("Bo", "Station"), ("Jo", "Dock"), ("Zee", "Tower"),
            ("Guest", "Dock"), ("Away", "Hill"),
        ])
    return src


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_contacts_first_then_same_site_and_no_private_broadcast(tmp_path, lang):
    src = copy_party(tmp_path)
    db = tmp_path / "game.db"
    opts = {"with_knowledge": True, "with_rumors": True}
    preview = transfer(src, db, "p", "bay", **opts)
    assert preview["rumors"] == 1 and "Missing ferry" not in str(preview)
    assert transfer(src, db, "p", "bay", apply=True, **opts) == preview | {"applied": True}
    with opened(tmp_path, lang) as gm:
        gm.panel_action("bay", view(gm)["revision"], "system_toggle", {"name": "needs"})
        row, = view(gm)["simulation"]["rumors"]
        assert row["hands"] == {"Jo": 0} and "private" not in str(row)
        s = act(gm, "wait 1m", "Kai")
        row, = s["simulation"]["rumors"]
        assert row["heard"] == ["Jo", "Zee"]
        assert row["hands"] == {"Jo": 0, "Zee": 1}
        assert "Zee" in row["reactions"] and "Jo" not in row["reactions"]
        assert "Missing ferry" in describe_person(gm.panel_view(s, s), {}, "Zee")
        assert "Missing ferry" not in describe_person(gm.panel_view(s, s), {}, "Guest")
        story = json.loads(gm.gm_story("bay"))["simulation"]
        assert set(story["heard_here"]) == {"Jo"} and not story.get("rumors")
    with opened(tmp_path, lang) as gm:
        row, = act(gm, "wait 24")["simulation"]["rumors"]
        assert row["hands"]["Bo"] == 2
        row, = act(gm, "wait 24")["simulation"]["rumors"]
        assert "Zee" not in row["reactions"] and row["hands"]["Al"] == 3
        row, = act(gm, "wait 24")["simulation"]["rumors"]
        assert row["hands"]["Guest"] == 1
        s = act(gm, "wait 24")
        assert "Away" not in s["simulation"]["rumors"][0]["heard"]
        s = act(gm, "deny 1")
        assert "Missing ferry" not in describe_person(gm.panel_view(s, s), {}, "Guest")
        assert not s["simulation"]["rumors"][0]["reactions"]
        gm.rewind("bay", s["revision"], steps=1)
        assert view(gm)["simulation"]["rumors"][0]["hands"]["Al"] == 3


@pytest.mark.parametrize("bad", [
    {"что": ""}, {"день": False}, {"в народе": "нет"}, {"руки": {"Jo": -1}},
    {"руки": {"Jo": True}}, {"руки": {"Al": 1}}, {"о ком": "Iris"},
    {"знают": ["Unknown"]}, {"знают": ["Jo", "Jo"]}, {"молчит": 1},
])
def test_rumors_require_review_and_invalid_rows_never_reach_profile(tmp_path, bad):
    src = copy_party(tmp_path, **bad)
    db = tmp_path / "game.db"
    with pytest.raises(ValueError):
        transfer(src, db, "p", "bay", apply=True, with_rumors=True)
    assert not db.exists()
    assert transfer(src, db, "p", "bay", apply=True, with_knowledge=True)["rumors"] == 0
    with opened(tmp_path) as gm:
        assert not view(gm)["simulation"]["rumors"]


@pytest.mark.parametrize("flag", ["молчит", "старо", "круг"])
def test_suppressed_and_closed_circles_do_not_spread(tmp_path, flag):
    src = copy_party(tmp_path, **{flag: "Dock" if flag == "круг" else True, "в народе": True})
    transfer(src, tmp_path / "game.db", "p", "bay", apply=True, with_rumors=True)
    with opened(tmp_path) as gm:
        s = act(gm, "wait 24")
        assert s["simulation"]["rumors"][0]["heard"] == ["Jo"]
        assert "Missing ferry" not in describe_person(gm.panel_view(s, s), {}, "Jo")
        act(gm, "message Jo|Any news?")
        assert "Missing ferry" not in act(gm, "wait 15m")["inbox"][-1]["текст"]


def test_public_reports_exclude_subjects_and_stop_after_ten_days(tmp_path):
    src = copy_party(tmp_path, **{"в народе": True, "о ком": ["Iris", "Guest", "Away"]})
    transfer(src, tmp_path / "game.db", "p", "bay", apply=True, with_rumors=True)
    with opened(tmp_path) as gm:
        gm.panel_action("bay", view(gm)["revision"], "system_toggle", {"name": "needs"})
        row, = act(gm, "wait 1m")["simulation"]["rumors"]
        assert len(row["heard"]) == 3 and not {"Guest", "Away"}.intersection(row["heard"])
        assert "Missing ferry" in str(json.loads(gm.gm_story("bay"))["simulation"]["town_talk"])
        for _ in range(10):
            s = act(gm, "wait 24")
        assert s["simulation"]["rumors"][0]["stale"]
        assert not json.loads(gm.gm_story("bay"))["simulation"]["town_talk"]


def test_rumor_refresh_renaming_and_past_witness_deletion(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        gm.gm_npc("bay", "Kit")
        gm.gm_npc("bay", "Stone", who="Golem")
        act(gm, "rumor Iris|Broken compass")
        s = act(gm, "rumor Iris|Broken compass")
        row, = s["simulation"]["rumors"]
        assert row["heard"] == ["Kit"]
        gm.panel_action("bay", s["revision"], "edit", {"op": "rename", "hero": "Iris", "first": "Ria"})
        row, = view(gm, "Ria")["simulation"]["rumors"]
        assert row["subject"] == "Ria" and row["about"] == ["Ria"]
        gm.panel_action("bay", view(gm, "Ria")["revision"], "edit", {"op": "npc", "delete": 1, "name": "Kit"})
        gm.gm_npc("bay", "Kit")
        row, = view(gm, "Ria")["simulation"]["rumors"]
        assert "Kit" not in row["heard"] and "Kit" not in row["hands"]


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_local_reports_stay_with_witnesses_until_public_release(tmp_path, lang):
    transfer(copy_party(tmp_path), tmp_path / "game.db", "p", "bay", apply=True)
    with opened(tmp_path, lang) as gm:
        local, = act(gm, "rumor_local Iris|New ferry")["simulation"]["rumors"]
        assert not local["public"] and local["heard"] == ["Guest", "Jo"]
        assert "New ferry" not in json.loads(gm.gm_story("bay"))["simulation"]["town_talk"]
        local, public = act(gm, "rumor Iris|New ferry")["simulation"]["rumors"]
        assert public["public"] and public["id"] != local["id"]
        local, public = act(gm, "wait 24")["simulation"]["rumors"]
        assert local["heard"] == ["Guest", "Jo"] and len(public["heard"]) == 4
        local, public = act(gm, "deny 1")["simulation"]["rumors"]
        assert local["denied"] and not public["denied"]
        gm.panel_action("bay", view(gm)["revision"], "system_toggle", {"name": "reputation"})
        act(gm, "rumor_local Iris|New ferry", reject=True)


def test_letter_sent_before_midnight_cannot_report_tomorrows_news(tmp_path):
    src = copy_party(tmp_path)
    with closing(sqlite3.connect(src)) as db, db:
        db.execute("UPDATE gm_parties SET clock=?", (json.dumps({"day": 1, "minute": 1380}),))
    transfer(src, tmp_path / "game.db", "p", "bay", apply=True, with_rumors=True, with_knowledge=True)
    with opened(tmp_path) as gm:
        act(gm, "message Zee|Any news?")
        s = act(gm, "wait 2")
        assert "Zee" in s["simulation"]["rumors"][0]["heard"]
        reply = s["inbox"][-1]
        assert reply["от"] == "Zee" and reply["в"] < 1440
        assert "Missing ferry" not in reply["текст"]
        act(gm, "message Zee|Any news?")
        assert "Missing ferry" in act(gm, "wait 15m")["inbox"][-1]["текст"]
