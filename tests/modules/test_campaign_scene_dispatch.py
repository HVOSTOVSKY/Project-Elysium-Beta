"""A saved turn may be completed by a second client before the first narrator starts."""

import json
from unittest.mock import Mock

import pytest
from test_campaign_resume import begin, open_party, state


def purchase(gm):
    return {
        "party": "bay", "hero": "Iris", "text": "buy", "revision": 1,
        "move_id": "3e" * 16, "created": state(gm)["created_at"],
    }


def replace(second):
    with second.db.transaction("test.replace"):
        second.db.execute("DELETE FROM gm_campaign WHERE campaign='bay'")
    second.gm_create("bay", "Island", "Fishing", "Jo")
    second.gm_mode("bay", "narrated")
    assert json.loads(second.gm_act("bay", "look", 1))["revision"] == 2


def test_other_client_already_finished_the_purchase(tmp_path, monkeypatch):
    first_chat = Mock(return_value={"narration": "The wrong parcel."})
    second_chat = Mock(return_value={"narration": "A single parcel arrives."})
    with open_party(tmp_path, first_chat) as (first, client):
        begin(first)
        before = state(first)
        move = purchase(first)
        complete = first._complete_scene
        saved = {}

        def dispatch(*args, **kwargs):
            with open_party(tmp_path, second_chat) as (second, other):
                pending = state(second)
                assert pending["scene_retry"] and pending["coins"] < before["coins"]
                assert second.move_revision("bay", move["move_id"]) == 2
                saved.update(other.game_act({"party": "bay", "revision": 2, "action": "retry_narration"}))
            return complete(*args, **kwargs)

        monkeypatch.setattr(first, "_complete_scene", dispatch)
        answer = client.game_say(move)
        second_chat.assert_called_once()
        first_chat.assert_not_called()
        assert answer["revision"] == 2 and answer["narration"] == "A single parcel arrives."
        assert not first._scenes_running
    with open_party(tmp_path, first_chat) as (gm, web):
        assert gm.move_revision("bay", move["move_id"]) == 2
        with pytest.raises(ValueError, match="stale"):
            web.game_say(move)
        actual = state(gm)
        assert actual["narrations"] == 1 and not actual.get("scene_retry")
        for key in ("coins", "bag", "minute", "hour", "history", "narration"):
            assert actual[key] == saved[key] == answer[key]
        gm.rewind("bay", 2)
        assert state(gm)["coins"] == before["coins"]
        assert gm.move_revision("bay", move["move_id"]) is None


@pytest.mark.parametrize("change", ["replace", "same_revision", "undo"])
def test_first_dispatch_cannot_narrate_an_unrelated_world(tmp_path, monkeypatch, change):
    chat = Mock(return_value={"narration": "This was not requested."})
    with open_party(tmp_path, chat) as (gm, _):
        begin(gm)
        complete = gm._complete_scene
        snapshots = []

        def dispatch(*args, **kwargs):
            with open_party(tmp_path) as (second, _):
                if change == "replace":
                    replace(second)
                elif change == "same_revision":
                    with second.db.transaction("test.edit"):
                        second.db.execute("UPDATE gm_campaign SET world=json_set(world,'$.weather_note','wind')")
                else:
                    second.rewind("bay", 2)
                snapshots.append(second._read_snapshot("bay")[0])
            return complete(*args, **kwargs)

        monkeypatch.setattr(gm, "_complete_scene", dispatch)
        answer = json.loads(gm.gm_act("bay", "buy", 1))
        chat.assert_not_called()
        assert answer.get("narration_error", answer.get("error")) == "stale"
        if change == "replace":
            assert answer == {"error": "stale"}
        assert snapshots == [gm._read_snapshot("bay")[0]]
        assert not gm._scenes_running


@pytest.mark.parametrize("moment", ["before", "during", "after"])
def test_reused_name_never_returns_the_new_party_to_the_previous_client(tmp_path, monkeypatch, moment):
    def swap():
        with open_party(tmp_path) as (other, _):
            replace(other)

    def scene(*args, **kwargs):
        if moment == "during":
            swap()
        return {"narration": "The parcel arrives."}

    chat = Mock(side_effect=scene)
    with open_party(tmp_path, chat) as (gm, _):
        begin(gm)
        narrate = gm._narrate

        def dispatch(*args, **kwargs):
            if moment == "before":
                swap()
            result = narrate(*args, **kwargs)
            if moment == "after":
                swap()
            return result

        monkeypatch.setattr(gm, "_narrate", dispatch)
        answer = json.loads(gm.gm_act("bay", "buy", 1))
        assert chat.call_count == (0 if moment == "before" else 1)
        assert answer == {"error": "stale"}
        assert gm._read("bay")["name"] == "Jo"
        assert not gm._scenes_running
