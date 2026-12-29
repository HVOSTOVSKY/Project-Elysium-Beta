"""A choice or a character plan applies only to the scene that requested it."""

import json
from types import SimpleNamespace

import pytest
from test_campaign_employment import opened


@pytest.mark.parametrize("change", ["stop", "close", "replace", "live"])
def test_late_npc_plan_cannot_update_a_detached_world(tmp_path, change):
    with opened(tmp_path) as gm:
        gm.gm_create("bay", "Port", "Find a map", "Iris")
        gm.gm_npc("bay", "Mara", who="Pilot", wants="Repair ship")
        source, before = gm._read_snapshot("bay")
        called = []

        def answer(*args, **kwargs):
            called.append(True)
            if change in ("stop", "close"):
                gm.teardown()
                if change == "close":
                    gm.db.close()
            elif change == "replace":
                gm.ctx = SimpleNamespace(store=gm.ctx.store, cfg=gm.ctx.cfg)
            return {"first": "Buy paint", "second": "Fix boat", "third": "Launch", "pace": "2h"}

        gm.ctx.llm = SimpleNamespace(chat_json=answer)

        def plan():
            return gm.panel_action("bay", before["turn"], "npc_generate", {"name": "Mara"})

        if change == "live":
            assert plan()["revision"] == before["turn"] + 1
            assert gm._read("bay")["npcs"]["Mara"]["project"]["goal"] == "Repair ship"
        else:
            with pytest.raises(ValueError, match="^offline$"):
                plan()
        assert len(called) == 1
    if change != "live":
        with opened(tmp_path) as gm:
            assert gm._read_snapshot("bay")[0] == source


@pytest.mark.parametrize("change", ["rewrite", "replace", "live"])
def test_choice_must_still_belong_to_the_same_scene(tmp_path, monkeypatch, change):
    from plugins.gm import shift_play

    with opened(tmp_path) as gm, opened(tmp_path) as other:
        gm.gm_create("bay", "Port", "Find a map", "Iris")
        gm.gm_act("bay", "look", 0)
        option = "wait 15 min"
        with gm.db.transaction("test.choice"):
            world = gm._read("bay")
            world.update(narration="The ferry is late.", choices=[option, "Visit the pier"])
            gm.db.execute("UPDATE gm_campaign SET world=?", (json.dumps(world),))
        check = shift_play.can_answer
        saved = []

        def interleave(state, hero):
            allowed = check(state, hero)
            if not saved:
                if change == "rewrite":
                    amended = dict(world, narration="The ferry is here.", choices=["Board the ferry"])
                    with other.db.transaction("test.rewrite"):
                        other.db.execute("UPDATE gm_campaign SET world=?", (json.dumps(amended),))
                elif change == "replace":
                    with other.db.transaction("test.replace"):
                        other.db.execute("DELETE FROM gm_campaign")
                    other.gm_create("bay", "Island", "Explore the cave", "Iris")
                    other.gm_act("bay", "look", 0)
                saved.append(other._read_snapshot("bay")[0])
            return allowed

        monkeypatch.setattr(shift_play, "can_answer", interleave)
        answer = json.loads(gm.choose("bay", option, 1))
        assert saved
        if change == "live":
            assert answer["revision"] == 2
        else:
            assert answer.get("error") == "stale", answer.get("revision")
            assert gm._read_snapshot("bay")[0] == saved[0]


@pytest.mark.parametrize("command", ["records", "outfit"])
@pytest.mark.parametrize("change", ["rewrite", "stop", "live"])
def test_recognised_sheet_command_cannot_edit_a_new_scene(tmp_path, monkeypatch, command, change):
    from test_work_commute import web

    with opened(tmp_path) as gm, opened(tmp_path) as other:
        gm.gm_create("bay", "Port", "Find the pilot", "Iris")
        if command == "records":
            gm.gm_npc("bay", "Mara", who="Pilot", wants="Repair ship")
            message = "Quote Mara: The ferry is late."
        else:
            gm.gm_item("bay", "Coat", "Iris", slot="body")
            web(gm).game_act({"party": "bay", "revision": gm._read("bay")["turn"],
                              "action": "cheat", "key": "outfits.save:Рабочая"})
            gm.gm_item("bay", "Jacket", "Iris", slot="body")
            message = "Переодеваюсь на работу"
        before = gm._read("bay")
        check = gm.local_command
        saved = []

        def classify(*args, **kwargs):
            resolved = check(*args, **kwargs)
            assert resolved[0] == command
            if change == "rewrite":
                with other.db.transaction("test.amend"):
                    other.db.execute("UPDATE gm_campaign SET world=json_set(world,'$.narration','Another scene')")
            elif change == "stop":
                gm.teardown()
            saved.append(other._read_snapshot("bay")[0])
            return resolved

        monkeypatch.setattr(gm, "local_command", classify)
        answer = json.loads(gm.play("bay", message, before["turn"]))
        assert len(saved) == 1
        if change == "live":
            assert answer["revision"] == before["turn"] + 1
        else:
            assert answer.get("error") == ("offline" if change == "stop" else "stale")
            assert other._read_snapshot("bay")[0] == saved[0]
