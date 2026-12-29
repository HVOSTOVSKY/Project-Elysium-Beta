"""Temporary guests use the campaign clock, including after transfer and restart."""

import json
import sqlite3
from contextlib import closing
from types import SimpleNamespace

import pytest
from test_campaign_employment import act, legacy, opened, view
from test_campaign_presence import move
from test_campaign_scene_reports import narrate
from test_campaign_scene_reports import scene as scene

from plugins.gm.keyart import composition
from tools.import_campaign import transfer


def status(gm):
    return json.loads(gm.actor_state("port", "Iris"))["simulation"]


def test_open_close_clock_boundary_and_rewind(scene):
    move(scene, "company only|Jo")
    start = status(scene)["minutes"]
    move(scene, "visit open|Courier|Parcel|30")
    assert status(scene)["minutes"] == start
    assert status(scene)["company"] == ["Jo", "Courier"]
    move(scene, "visit open|courier|Second parcel|60", reject=True)
    move(scene, "wait 29m")
    guest, = status(scene)["visits"]
    assert guest == {"name": "Courier", "reason": "Parcel", "place": "Bay", "start": start,
                     "end": start + 30, "remaining": 1}
    result = move(scene, "wait 1m")
    assert not result["simulation"]["visits"] and "Courier" in result["last"]
    assert result["simulation"]["company"] == ["Jo"]
    assert status(scene)["absent"]["Courier"]["since"] == start + 30
    move(scene, "talk Courier", reject=True)
    scene.rewind("port", result["revision"])
    assert status(scene)["visits"] == [guest]
    move(scene, "wait 2")
    assert status(scene)["absent"]["Courier"]["since"] == start + 30
    move(scene, "company auto")
    assert "Courier" not in composition(scene._read("port"))[1]


@pytest.mark.parametrize("minutes,expected", [("", 90), ("0", 90), ("1", 15), ("15", 15),
                                               ("59", 59), ("480", 480), ("720", 480)])
def test_span(scene, minutes, expected):
    move(scene, f"visit open|Jo|Haircut|{minutes}".rstrip("|"))
    assert status(scene)["visits"][0]["remaining"] == expected


@pytest.mark.parametrize("arg", [
    "open||Tea", "open|Iris", "open|iris", "open|Jo|Tea|1h", "open|Jo|Tea|-45", "open|Jo|Tea|5|7",
    "open|Al", "open|" + "n" * 81, "open|Bo|" + "a" * 81, "end|Jo", "clear", "close",
])
def test_invalid_guest_commands_are_atomic(scene, arg):
    before = scene._read("port")
    move(scene, "visit " + arg, reject=True)
    assert scene._read("port") == before


@pytest.mark.parametrize("lang,begin,finish", [
    ("en", "Visit: Stylist | Cut | 45", "Visit Stylist: -"),
    ("ru", "Визит: Стилист | Стрижка | 45", "Визит Стилист: -"),
    ("ja", "訪問：美容師 | カット | 45", "訪問 美容師：-"),
    ("zh", "来访：理发师 | 理发 | 45", "来访 理发师：-"),
])
def test_text_controls_do_not_require_model(tmp_path, lang, begin, finish):
    with opened(tmp_path, lang) as gm:
        gm.gm_create("bay", "Dock", "Find a pilot", "Iris")
        gm.ctx.llm = None
        def say(text):
            return json.loads(gm.play("bay", text, view(gm)["revision"]))["simulation"]
        assert say(begin)["visits"][0]["remaining"] == 45
        assert not say(finish)["visits"]
        say(begin)
        act(gm, "visit open|Jo|Tea")
        assert len(view(gm)["simulation"]["visits"]) == 2
        assert not say(begin.replace("：", ":").partition(":")[0] + ": -")["visits"]


@pytest.mark.parametrize("who,prose", [
    ("Курьер", "Пришёл курьер с посылкой."), ("Стилист", "Приехал стилист."),
    ("Врач", "Врач вошёл."), ("Courier", "The courier arrived."), ("Doctor", "Doctor arrived."),
    ("配達員", "配達員が到着した。"), ("快递员", "快递员到了。"),
])
def test_known_service_role_gets_a_visit_without_repeated_mentions(scene, who, prose):
    scene.gm_npc("port", who)
    move(scene, "company only|Jo")
    narrate(scene, prose)
    guest, = status(scene)["visits"]
    assert guest["remaining"] == 90 and guest["name"] == who and guest["reason"]
    assert status(scene)["company"] == ["Jo", who]
    narrate(scene, "The door creaks.")
    narrate(scene, prose)
    same, = status(scene)["visits"]
    assert same["end"] == guest["end"] and same["remaining"] < 90
    assert who in composition(scene._read("port"))[1]
    move(scene, "wait 90m")
    assert who not in composition(scene._read("port"))[1]


@pytest.mark.parametrize("prose", [
    "Вызвали врача.", "Врач не пришёл.", "Если придёт врач, дверь откроют.", "Приехал врачебный экипаж.",
    "Приехал Jo, врач ждал.", "Jo arrived.", "They called the courier.", "The courier arrived?",
    "The courier never arrived.", "Only a bell rang.\nChoices: The courier arrived.",
    "配達員が到着したら、知らせて。", "快递员没有到。", "Врач пришёл во сне.",
])
def test_request_nonvisitor_or_uncertain_arrival_is_not_a_visit(scene, prose):
    for who in ("Врач", "Courier", "配達員", "快递员"):
        scene.gm_npc("port", who)
    move(scene, "company only|Jo")
    narrate(scene, prose)
    assert not status(scene)["visits"]


def test_departure_stops_visit_and_witnesses_follow_arrival_order(scene):
    scene.gm_npc("port", "Courier")
    move(scene, "company only|Jo")
    assert not narrate(scene, "You stole the bag. The courier arrived.")
    row, = narrate(scene, "You stole a key. Courier left.")
    assert row["heard"] == ["Courier", "Jo"]
    assert not status(scene)["visits"] and status(scene)["company"] == ["Jo"]
    move(scene, "visit open|Courier|Parcel")
    move(scene, "company far|Courier")
    assert not status(scene)["visits"]
    move(scene, "company back|Courier")
    move(scene, "wait 120m")
    assert "Courier" in status(scene)["company"]


def test_guest_is_local_and_does_not_follow_the_player(scene):
    move(scene, "visit open|Jo|Checkup|480")
    move(scene, "travel Hill")
    assert "Jo" not in composition(scene._read("port"))[1]
    assert status(scene)["visits"][0]["place"] == "Bay"
    move(scene, "travel Bay")
    assert "Jo" in composition(scene._read("port"))[1]
    move(scene, "visit end|Jo")
    assert "Jo" not in composition(scene._read("port"))[1]


def test_visit_beats_daily_schedule_and_disappears_on_deletion(scene):
    scene.gm_place("port", "Hill")
    move(scene, "schedule Jo|06:00=Bay;06:15=Hill")
    move(scene, "visit open|Jo|Lesson|60")
    move(scene, "wait 20m")
    assert "Jo" in composition(scene._read("port"))[1]
    assert status(scene)["routines"]["Jo"]["place"] == "Bay"
    move(scene, "wait 40m")
    assert scene._read("port")["npcs"]["Jo"]["location"] == "Hill"
    move(scene, "visit open|Bo|Parcel")
    scene.panel_action("port", scene._read("port")["turn"], "edit", {"op": "npc", "delete": 1, "name": "Bo"})
    assert not status(scene)["visits"]


def test_retry_and_long_prompt(scene):
    scene.gm_npc("port", "Doctor")
    rev = scene._read("port")["turn"]
    result = json.loads(scene._resolve_turn("port", "look", rev, player_text="Doctor arrived."))
    assert result["scene_retry"] and not status(scene)["visits"]
    scene.ctx.llm = SimpleNamespace(chat_json=lambda *a, **kw: {"narration": "Doctor arrived."})
    done = json.loads(scene.retry_narration("port", rev + 1))
    assert done["simulation"]["visits"][0]["remaining"] == 90
    saved = scene._read("port")
    saved["bag"] = {f"crate {i}": 1 for i in range(1500)}
    with scene.db.transaction():
        scene.db.execute("UPDATE gm_campaign SET world=?", (json.dumps(saved),))
    prompts = []
    def reply(messages, schema, **kwargs):
        prompts.append(json.loads(messages[-1]["content"]))
        return {"narration": "The examination continues."}
    scene.ctx.llm = SimpleNamespace(chat_json=reply)
    scene._resolve_turn("port", "look", rev + 1, player_text="Wait.")
    assert prompts[-1]["simulation"]["visits"] == status(scene)["visits"]


def test_history_drops_oldest_closed_visit_first(scene):
    move(scene, "visit open|Jo|Lesson")
    for i in range(14):
        move(scene, f"visit open|Bo|Package {i}")
        move(scene, "visit end|Bo")
    assert len(scene._read("port")["visits"]) == 12
    assert [r["name"] for r in status(scene)["visits"]] == ["Jo"]


def make_fixture(tmp_path, records):
    src = legacy(tmp_path, [], minute=1430, world={"визиты": records, "company": {"place": "Dock", "names": ["Jo"]}})
    with closing(sqlite3.connect(src)) as db, db:
        db.execute("CREATE TABLE gm_npcs(party_key,name,place)")
        db.execute("INSERT INTO gm_npcs VALUES('p','Jo','Dock')")
    return src


def original(who="Jo", start=1410, until=1445):
    return {"кто": who, "зачем": "Private parcel", "с": start, "до": until, "статус": "идёт"}


def test_reviewed_transfer_midnight_and_restart(tmp_path):
    src = make_fixture(tmp_path, [original(), original("Bo", 1400, 1429),
                                  original("Kim") | {"статус": "кончен"}])
    dest = tmp_path / "game.db"
    before = src.read_bytes()
    report = transfer(src, dest, "p", "bay", with_visits=True)
    assert report["active_visits"] == 1 and report["expired_visits"] == 1
    assert "Private" not in str(report) and not dest.exists()
    assert transfer(src, dest, "p", "bay", with_visits=True, apply=True) == report | {"applied": True}
    assert src.read_bytes() == before
    with opened(tmp_path) as gm:
        assert view(gm)["simulation"]["visits"][0]["remaining"] == 15
        assert "Bo" not in composition(gm._read("bay"))[1]
        act(gm, "wait 14m")
    with opened(tmp_path) as gm:
        assert view(gm)["simulation"]["visits"][0]["remaining"] == 1
        assert not act(gm, "wait 1m")["simulation"]["visits"]
        assert "Jo" not in composition(gm._read("bay"))[1]


@pytest.mark.parametrize("raw", [
    {}, [None], [original(), original()], [original("Iris")], [original(start=True)],
    [original(until=100)], [original(until=2100)], [original(start=1431)],
    [original() | {"зачем": []}], [original() | {"статус": "?"}], [original()] * 13,
])
def test_malformed_visits_do_not_leave_partial_import(tmp_path, raw):
    src = make_fixture(tmp_path, raw)
    dest = tmp_path / "game.db"
    with pytest.raises(ValueError):
        transfer(src, dest, "p", "bay", with_visits=True, apply=True)
    assert not dest.exists()
    transfer(src, dest, "p", "bay", apply=True, with_knowledge=True)
    with opened(tmp_path) as gm:
        assert not view(gm)["simulation"]["visits"] and "Private" not in str(view(gm))


def test_absent_guests_cannot_grant_favors_and_clock_edits_expire_once(scene):
    move(scene, "visit open|Jo|Parcel|30")
    scene.panel_action("port", scene._read("port")["turn"], "edit", {"op": "time", "value": "20.01.2026, 07:00"})
    assert not status(scene)["visits"]
    move(scene, "favor Jo|Key", reject=True)
    move(scene, "promise Jo|Help", reject=True)
    move(scene, "company back|Jo")
    move(scene, "favor Jo|Key")


def test_visitor_has_priority_for_location_when_a_letter_arrives(scene):
    from plugins.gm import correspondence

    scene.gm_place("port", "Hill")
    move(scene, "schedule Jo|06:00=Bay;06:15=Hill")
    move(scene, "visit open|Jo|Lesson|45")
    move(scene, "wait 1")
    state = scene._read("port")
    for at, place in ((380, "Bay"), (410, "Hill")):
        assert place in correspondence.answer(state, state, "Jo", state["npcs"]["Jo"], at, "Where?", scene.lines)


def test_clock_correction_keeps_active_visitor_in_the_present(scene):
    move(scene, "visit open|Jo|Parcel|30")
    move(scene, "wait 5m")
    scene.panel_action("port", scene._read("port")["turn"], "edit", {"op": "time", "back": 60})
    sim = status(scene)
    guest, = sim["visits"]
    assert guest["start"] <= sim["minutes"] and guest["remaining"] == 25
    assert "Jo" in sim["nearby"]
    move(scene, "wait 25m")
    assert not status(scene)["visits"]
