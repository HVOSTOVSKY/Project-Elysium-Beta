"""Presence changes must reflect the saved scene and its order of events."""

import json
import sqlite3
from contextlib import closing
from types import SimpleNamespace

import pytest
from test_campaign_employment import legacy, opened, view
from test_campaign_scene_reports import narrate
from test_campaign_scene_reports import scene as scene

from plugins.gm.keyart import composition
from plugins.gm.npc_cards import people
from tools.import_campaign import transfer


def move(gm, cmd, *, reject=False):
    rev = gm._read("port")["turn"]
    out = json.loads(gm._resolve_turn("port", cmd, rev))
    assert ("error" in out) == reject, out
    return out


@pytest.mark.parametrize("leave,far,back", [
    ("Jo left the room.", "Jo is abroad.", "Jo came back."),
    ("Jo уехала в столицу.", "Jo в отъезде.", "Jo вернулась."),
    ("Joは部屋を出た。", "Joは遠くにいる。", "Joが戻ってきた。"),
    ("Jo离开了房间。", "Jo在外地。", "Jo回来了。"),
])
def test_saved_departure_and_return(scene, leave, far, back):
    move(scene, "company only|Jo")
    narrate(scene, leave)
    state = scene._read("port")
    assert state["absent"]["Jo"]["status"] == "gone" and composition(state)[1] == []
    move(scene, "company add|Jo", reject=True)
    move(scene, "company auto")
    out = people(scene._read("port"), scene.lines)
    assert out["near_count"] == 2
    assert not next(n for n in out["npcs"] if n["name"] == "Jo")["available"]
    move(scene, "talk Jo", reject=True)
    narrate(scene, far)
    assert scene._read("port")["absent"]["Jo"]["status"] == "far"
    narrate(scene, back)
    assert "Jo" in composition(scene._read("port"))[1]


@pytest.mark.parametrize("prose", [
    "Jo left a note.", "Jo left the door open.", "Jo returned a book.", "Jo came back?",
    "Jo left for the kitchen.", "Jo left in a dream.", "Jo did not leave.", "Jo is far from happy.",
    "Jo said Bo left.", "Bo said, “Look. Jo left.”", "Bo remembers.\nChoices: Jo left.",
    "Joanna left.", "Jo ушла за чаем.", "Jo не ушла.", "Jo далеко не глупа.",
    "Во сне Jo ушла.", "Jo ушла бы.", "Тихо.\nChoices: Jo ушла.", "Jo ушла на кухню.",
    "Jo ушла, если верить слухам.", "Joが帰ったら、話そう。", "Joは出ていない。",
    "Joは部屋を出たと言われた。", "Jo没有离开。", "Jo离开了房间吗？", "Jo离开了的话，我们就走。",
])
def test_ambiguous_prose_never_removes_someone(scene, prose):
    narrate(scene, prose)
    assert not scene._read("port").get("absent")


def test_event_order_and_actor(scene):
    assert not narrate(scene, "Jo left. You stole the keys. Jo returned.")
    assert not scene._read("port").get("absent")
    report, = narrate(scene, "You stole the keys. Jo left. Bo is abroad.")
    assert report["heard"] == ["Bo", "Jo"]
    assert set(scene._read("port")["absent"]) == {"Jo", "Bo"}
    narrate(scene, "Jo вернулась, но затем ушла. Bo приехала. Al returned. Iris left.")
    assert set(scene._read("port")["absent"]) == {"Jo"}
    assert scene._read("port")["npcs"]["Al"]["location"] == "Hill"


def test_no_reputation_dependency_and_retry_undo(scene):
    scene.panel_action("port", scene._read("port")["turn"], "system_toggle", {"name": "reputation"})
    rev = scene._read("port")["turn"]
    preview = json.loads(scene._resolve_turn("port", "look", rev, player_text="Jo left."))
    assert preview["scene_retry"] and not preview["simulation"]["absent"]
    scene.ctx.llm = SimpleNamespace(chat_json=lambda *a, **kw: {"narration": "Jo left."})
    out = json.loads(scene.retry_narration("port", rev + 1))
    assert out["simulation"]["absent"]["Jo"]["status"] == "gone"
    assert json.loads(scene.retry_narration("port", rev + 1)) == {"error": "stale"}
    scene.rewind("port", rev + 1)
    assert not scene._read("port").get("absent")


def test_manual_actions_and_deletion(scene):
    move(scene, "company only|Bo")
    move(scene, "company far|Bo")
    step = move(scene, "company back|Bo")
    assert step["simulation"]["company"] == ["Bo"]
    move(scene, "company back|Bo", reject=True)
    move(scene, "company gone|Al", reject=True)
    move(scene, "company gone|Bo")
    out = move(scene, "company clear")
    assert not out["simulation"]["absent"] and out["simulation"]["company"] == []
    move(scene, "company gone|Jo")
    scene.panel_action("port", scene._read("port")["turn"], "edit", {"op": "npc", "delete": 1, "name": "Jo"})
    assert not scene._read("port").get("absent")


def test_short_and_long_prompts(scene):
    move(scene, "company far|Jo")
    prompts = []

    def reply(messages, schema, **kwargs):
        prompts.append(json.loads(messages[-1]["content"]))
        if "verb" in schema["properties"]:
            return {"verb": "look", "argument": "-"}
        return {"narration": "Jo sent a message."}

    scene.ctx.llm = SimpleNamespace(chat_json=reply)
    for large in (False, True):
        saved = scene._read("port")
        if large:
            saved["bag"] = {f"crate {i}": 1 for i in range(1500)}
            with scene.db.transaction():
                scene.db.execute("UPDATE gm_campaign SET world=?", (json.dumps(saved),))
        result = json.loads(scene.play("port", "I take a closer look.", saved["turn"]))
        assert result.get("narration") and "Jo" not in prompts[-2]["people"]
        assert prompts[-1]["simulation"]["absent"]["Jo"]["status"] == "far"
        if large:
            assert "Jo" not in prompts[-1]["cast_now"]


@pytest.mark.parametrize("flag", ["with_knowledge", "with_rumors", None])
def test_reviewed_import_without_explicit_cast(tmp_path, flag):
    world = {"присутствие": {"Jo": {"статус": "далеко", "детали": "Private", "когда": "день 1, 09:31"},
                              "Bo": {"статус": "ушла"}, "Lost": {"статус": "ушла"}}}
    src = legacy(tmp_path, [], world=world)
    with closing(sqlite3.connect(src)) as db, db:
        db.execute("CREATE TABLE gm_npcs(party_key,name,place)")
        db.executemany("INSERT INTO gm_npcs VALUES('p',?,?)", [("Jo", "Dock"), ("Bo", "Dock")])
    result = transfer(src, tmp_path / "game.db", "p", "bay", apply=True, **({flag: True} if flag else {}))
    assert result["absent_npcs"] == (2 if flag else 0)
    with opened(tmp_path) as gm:
        current = view(gm)
        assert "Private" not in str(current) and "Private" not in str(result)
        assert people(gm._read("bay"), gm.lines)["near_count"] == (0 if flag else 2)
        if flag:
            assert current["simulation"]["absent"]["Jo"] == {"status": "far", "since": 571}


@pytest.mark.parametrize("away,back", [
    ("Presence Jo: away", "Presence Jo: back"),
    ("Присутствие Jo: далеко", "Присутствие Jo: рядом"),
    ("所在 Jo：遠出中", "所在 Jo：戻った"),
    ("在场 Jo：外出", "在场 Jo：返回"),
])
def test_correct_presence_in_player_chat_without_a_model(scene, away, back):
    def say(text):
        return json.loads(scene.play("port", text, scene._read("port")["turn"]))["simulation"]
    assert say(away)["absent"]["Jo"]["status"] == "far"
    assert not say(back)["absent"]


def test_recent_sighting_survives_travel_then_expires(scene):
    from plugins.gm.campaigns import Party

    move(scene, "company only|Jo")
    move(scene, "company gone|Jo")
    state = scene._read("port")
    party = Party(state)
    assert party.where_seen("Jo") == ("Bay", 0)
    state["location"] = "Hill"
    state["hour"] += 3
    assert party.where_seen("Jo") == ("Bay", 180)
    assert party.where_seen("Jo", within=179) is None
    state["hour"] += 1
    assert party.where_seen("Jo") is None and party.where_seen("Bo") is None


def test_ambiguous_first_names_and_dialogue(scene):
    scene.gm_npc("port", "May Hill")
    scene.gm_npc("port", "May Lee")
    narrate(scene, 'May left. Jo has left a message. "Bo left."')
    assert not scene._read("port").get("absent")
    narrate(scene, "May Hill left. Jo came back. Bo left, then returned.")
    assert set(scene._read("port")["absent"]) == {"May Hill"}


@pytest.mark.parametrize("record", [
    {"присутствие": {"Jo": {"статус": "unexpected"}}},
    {"присутствие": {"Jo": "далеко"}},
    {"seen": {"Jo": {"place": "Dock", "at": True}}},
    {"seen": {"Jo": {"place": "Dock", "at": -1}}},
])
def test_malformed_reviewed_records_never_create_a_partial_save(tmp_path, record):
    src = legacy(tmp_path, [], world=record)
    with closing(sqlite3.connect(src)) as db, db:
        db.execute("CREATE TABLE gm_npcs(party_key,name,place)")
        db.execute("INSERT INTO gm_npcs VALUES('p','Jo','Dock')")
    dest = tmp_path / "game.db"
    with pytest.raises(ValueError):
        transfer(src, dest, "p", "bay", apply=True, with_knowledge=True)
    assert not dest.exists()
    transfer(src, dest, "p", "bay", apply=True)
