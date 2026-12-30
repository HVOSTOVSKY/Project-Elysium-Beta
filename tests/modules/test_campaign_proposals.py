"""A scene can change the inventory after the action itself has committed."""

import json
from unittest.mock import Mock

import pytest
from test_campaign_resume import open_party

from ely.core.llm import Reply, ToolCall


def request(state, action, **data):
    return {
        "party": state["party"], "hero": state["hero"]["name"],
        "revision": state["revision"], "stamp": state["assistant"]["stamp"],
        "action": action, **data,
    }


def lend_token(gm, web):
    gm.gm_create("bay", "Harbour", "Find the ferry", "Iris")
    gm.gm_npc("bay", "Ada")
    gm.gm_item("bay", "Silver token", "Iris")
    gm.gm_mode("bay", "narrated")
    gm.ctx.llm.chat_json = Mock(
        side_effect=[{"narration": "You handed the silver token to Ada."}, {}]
    )
    assert "Iris → Ada" in json.loads(gm.gm_act("bay", "look", 3))["narration"]
    pending = json.loads(gm.gm_act("bay", "look", 4))
    assert pending["scene_retry"] and not pending["bag"].get("Silver token")
    return web.game_state("bay", "Iris")


def return_token(root):
    answer = {"narration": "Ada gave you the silver token."}
    with open_party(root, Mock(return_value=answer)) as (gm, web):
        saved = web.game_act({"party": "bay", "action": "retry_narration", "revision": 5})
        assert saved["revision"] == 5 and saved["bag"]["Silver token"] == 1
        assert "Ada → Iris" in saved["narration"]


def propose(tool="gm_item"):
    args = {"what": "Silver token"} if tool == "gm_item" else {}
    return Reply(tool_calls=[ToolCall("test", tool, args)], finish="tool_calls")


@pytest.mark.parametrize("tool", ["gm_item", "gm_sheet_show"])
def test_delayed_suggestion_cannot_use_a_scene_before_recovery(tmp_path, tool):
    with open_party(tmp_path, Mock()) as (gm, web):
        state = lend_token(gm, web)

        def late(*args, **kwargs):
            assert not gm.db.in_transaction
            return_token(tmp_path)
            return propose(tool)

        gm.ctx.llm.chat = late
        with pytest.raises(ValueError, match=gm.game_labels["stale"]):
            web.game_act(request(state, "table_propose", text="Check my silver token"))
        assert "pending" not in web.game_state("bay")["assistant"]


def test_confirming_old_proposal_cannot_duplicate_a_returned_token(tmp_path):
    with open_party(tmp_path, Mock()) as (gm, web):
        state = lend_token(gm, web)
        gm.ctx.llm.chat = Mock(return_value=propose())
        pending = web.game_act(request(state, "table_propose", text="Add the silver token"))["pending"]
        accept = request(state, "table_accept", token=pending["token"])
    return_token(tmp_path)
    with open_party(tmp_path) as (gm, web):
        current = web.game_state("bay")
        assert current["revision"] == state["revision"]
        with pytest.raises(ValueError, match=gm.game_labels["stale"]):
            web.game_act(accept)
        assert "pending" not in current["assistant"]
        assert gm._read("bay")["bag"]["Silver token"] == 1
        assert gm._read("bay")["turn"] == 5


def test_recovering_a_scene_revokes_only_its_confirmations_atomically(tmp_path, monkeypatch):
    from ely.core.scope import reset_scope, set_scope

    with open_party(tmp_path, Mock()) as (gm, _):
        def pending():
            return [row[0] for row in gm.db.execute("SELECT scope FROM gm_table_requests ORDER BY scope")]

        owner = "forum:10:2"
        token = set_scope(owner)
        try:
            gm.gm_create("bay", "Island", "Sail", "Iris")
            gm.gm_mode("bay", "narrated")
            scene = {"narration": "The ferry arrives."}
            gm.ctx.llm.chat_json = Mock(side_effect=[{}, scene, scene])
            assert json.loads(gm.gm_act("bay", "look", 1))["scene_retry"]
            keep = ["default", "forum:10:20/member/8/actor/Iris"]
            group = [owner, owner + "/member/7", owner + "/member/8/actor/Iris"]
            with gm.db.transaction():
                for actor in keep + group:
                    gm.db.execute(
                        "INSERT INTO gm_table_requests VALUES(?, 'bay', 2, ?, 'abc', 'gm_item', '{}')",
                        (actor, gm._read("bay")["created_at"]),
                    )
            unchanged = pending()

            def interrupt(*args):
                assert pending() == keep
                raise RuntimeError("interrupted")

            with monkeypatch.context() as m:
                m.setattr(gm, "finish_capture", interrupt)
                with pytest.raises(RuntimeError, match="interrupted"):
                    gm.retry_narration("bay", 2)
            assert pending() == unchanged and gm._read("bay")["pending_scene"]["turn"] == 2
            assert json.loads(gm.retry_narration("bay", 2))["narration"] == "The ferry arrives."
            assert pending() == keep
        finally:
            reset_scope(token)


def test_disconnected_gm_cannot_leave_proposals_for_next_session(tmp_path):
    with open_party(tmp_path, Mock()) as (gm, web):
        gm.gm_create("bay", "Harbour", "Find the ferry", "Iris")
        state = web.game_state("bay")

        def disconnect(*args, **kwargs):
            gm.teardown()
            return propose()

        gm.ctx.llm.chat = disconnect
        with pytest.raises(ValueError, match=gm.game_labels["offline"]):
            web.game_act(request(state, "table_propose", text="Add the silver token"))
    with open_party(tmp_path) as (gm, web):
        assert "pending" not in web.game_state("bay")["assistant"]
