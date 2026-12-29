"""Exercise Telegram actions and narration from the selected character's perspective."""

import json
from unittest.mock import Mock

import pytest
from test_forum_party import draft, select, start, world
from test_telegram_topics import bot as bot

from ely.core.llm import Reply, ToolCall


def pair(c):
    start(c)
    c.send(button=draft(c, 73, "Mira"), user=73)
    select(c, 72, "Kai")
    select(c, 73, "Mira")


def choose(c, tool, **args):
    c.app.llm.chat = Mock(
        return_value=Reply(
            tool_calls=[ToolCall("fixture", tool, args)], finish="tool_calls"
        )
    )


def test_character_follows_action_through_review_and_restart(bot):
    with bot() as c:
        pair(c)
        before = world(c)
        choose(c, "gm_item", what="Sextant")
        page = c.field(c.t["btn_table"], "Give me a sextant", user=73)
        request = json.loads(c.app.llm.chat.call_args.args[0][1]["content"])
        assert request["table"]["selected_hero"] == "Mira"
        assert "Mira" in page and "Sextant" in page
        assert world(c) == before
        confirm = c.buttons()[c.t["table_apply"]]
    with bot() as c:
        assert c.t["stale"] in c.send(button=confirm, user=72)
        assert "Sextant" in c.send(button=confirm, user=73)
        after = world(c)
        assert after["heroes"]["Mira"]["bag"]["Sextant"] == 1
        assert after["bag"] == before["bag"]
        assert c.t["stale"] in c.send(button=confirm, user=73)
        assert world(c) == after


@pytest.mark.parametrize("tool", ["gm_sheet_show", "gm_portrait"])
def test_current_sheet_and_portrait_default_to_visible_hero(bot, tool):
    with bot() as c:
        pair(c)
        before = world(c)
        choose(c, tool)
        page = c.field(c.t["btn_table"], "Describe me", user=73)
        assert "Mira" in page and "Kai" not in page
        assert world(c) == before


def test_explicit_recipient_wins_over_speakers_hero(bot):
    with bot() as c:
        pair(c)
        choose(c, "gm_item", what="Compass", who="Kai")
        page = c.field(c.t["btn_table"], "Give Kai a compass", user=73)
        assert "Kai" in page and "Compass" in page
        c.tap(c.t["table_apply"], user=73)
        assert world(c)["bag"]["Compass"] == 1
        assert "Compass" not in world(c)["heroes"]["Mira"]["bag"]


@pytest.mark.parametrize("action", ["btn_ask", "btn_table"])
def test_previous_prompt_expires_without_a_turn_when_hero_changes(bot, action):
    with bot() as c:
        pair(c)
        c.tap(c.t[action], user=73)
        prompt = len(c.sent)
        before = world(c)
        select(c, 73, "Kai")
        choose(c, "gm_sheet_show")
        page = c.send("Describe me", user=73, reply=prompt)
        assert c.t["stale"] in page
        c.app.llm.chat.assert_not_called()
        assert world(c) == before


def test_proposal_expires_on_switch_even_if_recipient_stays_the_same(bot):
    with bot() as c:
        pair(c)
        choose(c, "gm_item", what="Compass", who="Kai")
        c.field(c.t["btn_table"], "Give Kai a compass", user=73)
        confirm = c.buttons()[c.t["table_apply"]]
        select(c, 73, "Kai")
    with bot() as c:
        assert c.t["stale"] in c.send(button=confirm, user=73)
        assert "Compass" not in world(c)["bag"]


@pytest.mark.parametrize("large", [False, True])
def test_question_uses_selected_inventory_without_rewriting_party(bot, large):
    with bot() as c:
        pair(c)
        choose(c, "gm_item", what="Sextant")
        c.field(c.t["btn_table"], "Give me a sextant", user=73)
        c.tap(c.t["table_apply"], user=73)
        select(c, 73, "Mira")
        before = world(c)
        if large:
            before["history"].extend(
                dict(before["history"][-1], text="story " * 500) for _ in range(5)
            )
            c.app.store.db.execute(
                "UPDATE gm_campaign SET world=?", (json.dumps(before),)
            )
        answer = "На ремне висит секстант."
        c.app.llm.count = lambda text: len(text) // 3
        c.app.llm.chat = Mock(return_value=Reply(content=answer, finish="stop"))
        assert answer in c.field(c.t["btn_ask"], "Что у меня с собой?", user=73)
        frames = c.app.llm.chat.call_args.args[0]
        body = "\n".join(f["content"] for f in frames).split(
            "Current game state and dialogue follow.\n", 1
        )[1]
        scene = json.JSONDecoder().raw_decode(body)[0]["state"]
        assert scene["hero"] == scene["selected_hero"] == "Mira"
        assert scene["bag"]["Sextant"] == 1
        if large:
            assert "cast_now" in scene and "history" not in scene
        assert not c.app.llm.chat.call_args.kwargs.get("tools")
        assert world(c) == before


@pytest.mark.parametrize(
    "action,record", [("btn_ask", "gm_dialogue"), ("btn_table", "gm_table_requests")]
)
def test_hero_switch_during_generation_discards_reply(bot, action, record):
    with bot() as c:
        pair(c)
        before = world(c)
        db = c.app.store.db
        api = c.transport.rich.bot
        api.send = Mock(return_value={"message_id": 51})

        def switch(*args, **kwargs):
            assert (
                db.execute(
                    "UPDATE gm_player_focus SET hero='Kai' WHERE participant='73' AND hero='Mira'"
                ).rowcount
                == 1
            )
            if action == "btn_ask":
                if kwargs.get("on_delta"):
                    kwargs["on_delta"](
                        "В кармане лежит старый компас в потёртом кожаном чехле."
                    )
                return Reply(
                    content="В кармане лежит старый компас в потёртом кожаном чехле.",
                    finish="stop",
                )
            return Reply(
                tool_calls=[ToolCall("test", "gm_item", {"what": "Compass"})],
                finish="tool_calls",
            )

        c.app.llm.count = lambda text: len(text) // 3
        c.app.llm.chat = switch
        page = c.field(c.t[action], "Где лежит компас?", user=73)
        assert c.t["stale"] in page
        assert not db.execute(f"SELECT 1 FROM {record}").fetchall()
        api.send.assert_not_called()
        assert world(c) == before


def test_private_chat_rejects_a_question_for_a_previous_character(bot):
    with bot() as c:
        room = 72
        c.send(room=room)
        c.tap(c.b["open"], room=room)
        c.field(c.b["world"], "Estuary", room=room)
        c.field(c.b["premise"], "Board the ferry", room=room)
        c.field(c.b["hero"], "Kai", room=room)
        c.tap(c.b["start"], room=room)
        c.tap(c.t["btn_roster"], room=room)
        c.tap(c.t["btn_add_hero"], room=room)
        c.send("Mira", reply=len(c.sent), room=room)
        c.send("Navigator", reply=len(c.sent), room=room)
        c.tap(c.t["sheet_traits"][0], room=room)
        c.tap(c.t["sheet_traits"][1], room=room)
        c.send("Searching for the port", reply=len(c.sent), room=room)
        c.tap(c.t["sheet_save"], room=room)

        def switch(name):
            c.send(room=room)
            c.tap(next(label for label in c.buttons() if "Kai" in label), room=room)
            c.tap(c.t["btn_roster"], room=room)
            c.tap(
                next(label for label in c.buttons() if label.startswith(name + " · ")),
                room=room,
            )

        switch("Mira")
        c.tap(c.t["btn_ask"], room=room)
        prompt = len(c.sent)
        switch("Kai")
        choose(c, "gm_sheet_show")
        assert c.t["stale"] in c.send("Describe me", reply=prompt, room=room)
        c.app.llm.chat.assert_not_called()
        switch("Kai")
        assert "Kai" in c.field(c.t["btn_table"], "Describe me", room=room)


def test_drink_my_potion_infers_speaker_and_confirms_one_dose(bot):
    with bot() as c:
        pair(c)
        choose(c, "gm_thing", item="Mint", effects="hp: 3", kind="consumable", who="Mira")
        c.field(c.t["btn_table"], "Give Mira the potion", user=73)
        c.tap(c.t["table_apply"], user=73)
        select(c, 73, "Mira")
        choose(c, "gm_use", item="Mint")
        before = world(c)
        page = c.field(c.t["btn_table"], "Drink my potion", user=73)
        assert "Mira" in page and "Mint" in page
        request = json.loads(c.app.llm.chat.call_args.args[0][1]["content"])
        assert request["table"]["inventory"]["Mint"]["usable"] is True
        assert "+3" in request["table"]["inventory"]["Mint"]["effect"]
        assert world(c) == before
        assert c.t["table_apply"] in c.buttons()
        c.tap(c.t["table_apply"], user=73)
        assert not world(c)["heroes"]["Mira"]["bag"]["Mint"]
        assert before["bag"] == world(c)["bag"]


def test_shared_item_preview_resumes_without_giving_another_copy(bot):
    with bot() as c:
        pair(c)
        for who in ("Kai", "Mira"):
            choose(c, "gm_thing", name="Mint", who=who, kind="consumable", effects="hp: 3")
            c.field(c.t["btn_table"], f"Give {who} one dose", user=73)
            c.tap(c.t["table_apply"], user=73)
            select(c, 73, "Mira")
        before = world(c)
        choose(c, "gm_thing", item="MINT", effects="hp: 5")
        page = c.field(c.t["btn_table"], "Make doses stronger", user=73)
        assert c.t["table_shared_item"] in page and "Mint" in page
        assert world(c) == before
        confirm = c.buttons()[c.t["table_apply"]]
    with bot() as c:
        assert c.t["stale"] in c.send(button=confirm, user=72)
        c.send(button=confirm, user=73)
        after = world(c)
        assert after["things"]["Mint"]["effects"] == {"хп": 5}
        assert after["bag"]["Mint"] == after["heroes"]["Mira"]["bag"]["Mint"] == 1
        assert c.t["stale"] in c.send(button=confirm, user=73)
        assert world(c) == after
