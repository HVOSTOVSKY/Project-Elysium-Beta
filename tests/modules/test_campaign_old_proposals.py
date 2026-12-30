"""An obsolete table proposal must not block access to the saved campaign."""

import re
from unittest.mock import Mock

import pytest
from test_campaign_proposals import propose, request
from test_campaign_resume import open_party

from plugins.gm import table_tools


def prepare(gm, web):
    gm.gm_create("bay", "Harbour", "Find the ferry", "Iris")
    gm.ctx.llm.chat = Mock(return_value=propose())
    state = web.game_state("bay")
    order = web.game_act(request(state, "table_propose", text="Add the token"))["pending"]
    return state, request(state, "table_accept", token=order["token"])


@pytest.mark.parametrize(
    "tool,raw",
    [
        ("gm_item", '{"what":'),
        ("gm_item", "{}"),
        ("gm_item", "[]"),
        ("gm_retired", "{}"),
        ("gm_item", "[" * 1100 + "]" * 1100),
        ("gm_item", b"\xff"),
        ("gm_sheet_show", '{"who":"Iris"}'),
    ],
    ids=["truncated", "missing", "array", "obsolete", "deep", "binary", "read_only"],
)
def test_bad_preview_does_not_lock_the_party_or_replay_on_reconnect(tmp_path, tool, raw):
    with open_party(tmp_path, Mock()) as (gm, web):
        state, accept = prepare(gm, web)
        with gm.db.transaction():
            gm.db.execute("UPDATE gm_table_requests SET tool=?, args=?", (tool, raw))
        before = gm._read_snapshot("bay")[0]

    with open_party(tmp_path, Mock()) as (gm, web):
        refreshed = web.game_state("bay")
        assert "pending" not in refreshed["assistant"]
        row = gm.db.execute("SELECT token,tool,args FROM gm_table_requests").fetchone()
        assert tuple(row) == (accept["token"], tool, raw)
        with pytest.raises(ValueError, match=re.escape(gm.game_labels["table_invalid"])):
            web.game_act(accept)
        assert gm._read_snapshot("bay")[0] == before
        gm.ctx.llm.chat = Mock(return_value=propose())
        order = web.game_act(request(state, "table_propose", text="Add the token"))["pending"]
        assert order["token"] != accept["token"]
        with pytest.raises(ValueError, match=re.escape(gm.game_labels["stale"])):
            web.game_act(accept)
        assert web.game_act(accept | {"token": order["token"]})["revision"] == 1
        assert gm._read("bay")["bag"]["Silver token"] == 1


def test_chat_can_discard_a_broken_proposal_without_executing_it(tmp_path):
    with open_party(tmp_path, Mock()) as (gm, web):
        gm.gm_create("bay", "Harbour", "Find the ferry", "Iris")
        gm.ctx.llm.chat = Mock(return_value=propose())
        old = table_tools.request(gm, "bay", "Add a silver token")
        with gm.db.transaction():
            gm.db.execute("UPDATE gm_table_requests SET args=CAST(x'ff' AS TEXT)")
        assert gm.table_command("table bay", gm.game_labels) == gm.game_labels["table_invalid"]
        assert table_tools.review(gm, "bay", "discard", old["token"]) == {"cancelled": True}
        assert gm._read("bay")["turn"] == 0


@pytest.mark.parametrize("column", ["token", "tool", "args"])
def test_unreadable_draft_can_be_replaced_in_place(tmp_path, column):
    with open_party(tmp_path, Mock()) as (gm, web):
        state, old = prepare(gm, web)
        with gm.db.transaction():
            gm.db.execute(f"UPDATE gm_table_requests SET {column}=CAST(x'ff' AS TEXT)")
        assert "pending" not in web.game_state("bay")["assistant"]
        new = web.game_act(request(state, "table_propose", text="Add the token"))["pending"]
        assert new["token"] != old["token"]
        assert web.game_act(old | {"token": new["token"]})["revision"] == 1
