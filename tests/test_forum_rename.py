"""A borrowed name must never redirect another member's action."""

import json

from test_forum_focus import choose, pair, world
from test_forum_party import open_table
from test_telegram_topics import bot as bot

from ely.core.scope import reset_scope, set_scope


def test_giving_back_an_old_name_does_not_transfer_the_seat(bot):
    with bot() as c:
        pair(c)
        gm = c.app.registry.plugins["gm"].instance
        scope, key = gm.db.execute("SELECT scope,campaign FROM gm_campaign").fetchone()
        token = set_scope(scope)
        try:
            actor = world(c)["heroes"]["Mira"]
            renamed = json.loads(gm.gm_hero(key, actor["player"], "Lena"))
            assert renamed["result"]["name"] == "Lena"
            assert "error" not in json.loads(gm.gm_hero(key, "Navigator", "Mira"))
        finally:
            reset_scope(token)
        assert set(world(c)["heroes"]) == {"Lena", "Mira"}
    with bot() as c:
        open_table(c, 73)
        choose(c, "gm_item", what="Sextant")
        page = c.field(c.t["btn_table"], "Give me a sextant", user=73)
        assert c.app.llm.chat.called, page
        request = json.loads(c.app.llm.chat.call_args.args[0][1]["content"])
        assert request["table"]["selected_hero"] == "Lena"
        assert "Lena" in page
        c.tap(c.t["table_apply"], user=73)
        after = world(c)
        assert after["heroes"]["Lena"]["bag"]["Sextant"] == 1
        assert "Sextant" not in after["heroes"]["Mira"]["bag"]
        assert "Sextant" not in after["bag"]
