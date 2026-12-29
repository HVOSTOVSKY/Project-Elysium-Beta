"""Keep the exact campaign selected in Telegram across prompts and restarts."""

import json
from unittest.mock import Mock

import pytest
from test_telegram_topics import bot as bot

from ely.core.llm import Reply, ToolCall
from ely.core.scope import reset_scope, set_scope


def two_worlds(c, key):
    gm = c.app.registry.plugins["gm"].instance
    token = set_scope("telegram:72#t7")
    try:
        gm.gm_create("port", world="Secret", hero="Kit")
        gm.gm_create(key, world="Harbour", hero="Iris")
    finally:
        reset_scope(token)
    c.send(room=72)
    c.tap(next(label for label in c.buttons() if "Iris" in label), room=72)


def worlds(c):
    return {
        key: json.loads(state)
        for key, state in c.app.store.db.execute(
            "SELECT campaign,world FROM gm_campaign WHERE scope=?", ("telegram:72#t7",)
        )
    }


@pytest.mark.parametrize("key", ["port north", "port  北 | 2"])
def test_review_and_apply_target_the_selected_table(bot, key):
    with bot() as c:
        two_worlds(c, key)
        before = worlds(c)
        c.app.llm.chat = Mock(
            return_value=Reply(
                tool_calls=[
                    ToolCall("fixture", "gm_item", {"what": "Map", "who": "Iris"})
                ]
            )
        )
        page = c.field(c.t["btn_table"], "Give Iris a map", room=72)
        request = json.loads(c.app.llm.chat.call_args.args[0][1]["content"])
        assert [hero["name"] for hero in request["table"]["heroes"]] == ["Iris"]
        assert request["request"] == "Give Iris a map"
        assert "Map" in page and "Harbour" in page
        assert worlds(c) == before
        confirm = c.buttons()[c.t["table_apply"]]
    with bot() as c:
        assert "Map" in c.send(room=72, button=confirm)
        assert c.t["stale"] in c.send(room=72, button=confirm)
        after = worlds(c)
        assert after[key]["bag"]["Map"] == 1
        assert after["port"] == before["port"]


@pytest.mark.parametrize("key", ["port north", "port|two", "port  北 | 2"])
def test_interview_keeps_the_selected_table_and_free_text(bot, key):
    with bot() as c:
        two_worlds(c, key)
        before = worlds(c)
        c.tap(c.t["btn_roster"], room=72)
        assert "1/5" in c.tap(c.t["btn_add_hero"], room=72)
        prompt = len(c.sent)
    with bot() as c:
        assert "2/5" in c.send("Rin", reply=prompt, room=72)
        assert "3/5" in c.send("Pilot | Medic", reply=len(c.sent), room=72)
        c.tap(c.t["sheet_traits"][0], room=72)
        c.tap(c.t["sheet_traits"][1], room=72)
        page = c.send("Grew up by the sea", reply=len(c.sent), room=72)
        assert "Pilot | Medic" in page and "Rin" in page
        save = c.buttons()[c.t["sheet_save"]]
        assert worlds(c) == before
    with bot() as c:
        assert c.t["sheet_added"] in c.send(button=save, room=72)
        assert c.t["stale"] in c.send(button=save, room=72)
        after = worlds(c)
        assert after["port"] == before["port"]
        assert after[key]["heroes"]["Rin"]["role"] == "Pilot | Medic"


def test_plain_sheet_replies_remain_usable_after_rollback(bot):
    with bot() as c:
        two_worlds(c, "north")
        c.tap(c.t["btn_roster"], room=72)
        assert "1/5" in c.tap(c.t["btn_add_hero"], room=72)
        prefix = c.app.store.db.execute(
            "SELECT prefix FROM channel_prompts ORDER BY rowid DESC LIMIT 1"
        ).fetchone()[0]
        token = c.app.store.db.execute(
            "SELECT token FROM gm_sheet_drafts WHERE campaign='north'"
        ).fetchone()[0]
        assert prefix == f"/gm answer north {token}"
