"""Two participants at one installed Telegram table, including client restart."""

import json
from unittest.mock import Mock

from test_telegram_topics import bot as bot

from ely.core.llm import Reply, ToolCall


def start(c):
    c.send()
    c.tap(c.b["open"])
    c.field(c.b["world"], "Estuary")
    c.field(c.b["premise"], "Board the ferry")
    c.field(c.b["hero"], "Kai")
    c.tap(c.b["start"])


def open_table(c, user):
    c.send(user=user)
    return c.tap(next(label for label in c.buttons() if "Kai" in label), user=user)


def interview(c, user):
    open_table(c, user)
    c.tap(c.t["btn_roster"], user=user)
    return c.tap(c.t["btn_add_hero"], user=user)


def draft(c, user, name):
    assert "1/5" in interview(c, user)
    assert "2/5" in c.send(name, reply=len(c.sent), user=user)
    assert "3/5" in c.send("Navigator", reply=len(c.sent), user=user)
    c.tap(c.t["sheet_traits"][0], user=user)
    c.tap(c.t["sheet_traits"][1], user=user)
    assert name in c.send("Searching for the port", reply=len(c.sent), user=user)
    return c.buttons()[c.t["sheet_save"]]


def world(c):
    (state,) = c.app.store.db.execute("SELECT world FROM gm_campaign").fetchall()
    return json.loads(state[0])


def test_two_sheets_survive_restart_and_separate_saves(bot):
    with bot() as c:
        start(c)
        one = draft(c, 72, "Mira")
        two = draft(c, 73, "Ash")
        assert c.t["stale"] in c.send(user=73, button=one)
    with bot() as c:
        assert c.t["sheet_added"] in c.send(user=73, button=two)
        assert c.t["sheet_added"] in c.send(user=72, button=one)
        assert c.t["stale"] in c.send(user=73, button=two)
        assert set(world(c)["heroes"]) == {"Mira", "Ash"}


def test_cancelling_an_interview_never_discards_another_players_answers(bot):
    with bot() as c:
        start(c)
        one = draft(c, 72, "Mira")
        interview(c, 73)
        assert c.t["sheet_removed"] in c.tap(c.t["sheet_cancel"], user=73)
        assert c.t["sheet_added"] in c.send(button=one)


def test_two_table_proposals_stay_with_their_authors(bot):
    with bot() as c:
        start(c)

        def propose(user, name):
            open_table(c, user)
            c.app.llm.chat = Mock(
                return_value=Reply(
                    tool_calls=[
                        ToolCall("item", "gm_item", {"what": name, "who": "Kai"})
                    ],
                    finish="tool_calls",
                )
            )
            assert name in c.field(c.t["btn_table"], "Give Kai an item", user=user)
            return c.buttons()[c.t["table_apply"]]

        proposal = propose(72, "Map")
        other = propose(73, "Notebook")
        assert c.t["stale"] in c.send(button=proposal, user=73)
    with bot() as c:
        assert c.t["stale"] not in c.send(button=proposal)
        assert world(c)["bag"].get("Map") == 1
        assert c.t["stale"] in c.send(button=other, user=73)
        assert "Notebook" not in world(c)["bag"]


def select(c, user, name):
    open_table(c, user)
    c.tap(c.t["btn_roster"], user=user)
    label = next(label for label in c.buttons() if label.startswith(name + " · "))
    return c.tap(label, user=user)


def test_seated_players_keep_selected_hero_for_text_across_restart(bot):
    with bot() as c:
        start(c)
        save = draft(c, 73, "Mira")
        c.send(button=save, user=73)
        assert "Mira" in select(c, 73, "Mira")
        c.tap(c.t["btn_sit"], user=73)
        select(c, 72, "Kai")
        c.send("wait 15 min", user=73)
        assert world(c)["history"][-1]["actor"] == "Mira"
    with bot() as c:
        c.send("wait 15 min", user=72)
        assert world(c)["history"][-1]["actor"] == "Kai"
        assert "Mira" in open_table(c, 73)
        c.send("wait 15 min", user=73)
        assert world(c)["history"][-1]["actor"] == "Mira"


def test_sheet_cannot_be_updated_after_an_unrelated_move(bot):
    with bot() as c:
        start(c)
        save = draft(c, 73, "Mira")
        open_table(c, 72)
        c.tap(c.t["btn_sit"])
        c.send("wait 15 min")
        assert c.t["stale"] in c.send(button=save, user=73)
        assert not world(c).get("heroes")


def test_pre_upgrade_private_drafts_keep_their_tokens(bot):
    from ely.core.scope import reset_scope, set_scope

    with bot() as c:
        game = c.app.registry.plugins["gm"].instance
        game.gm_create("port", "Estuary", "Board the ferry", "Kai")
        game.gm_create("bay", "Bay", "Find the captain", "June")
        db = c.app.store.db
        with db.transaction():
            for table in ("gm_sheet_drafts", "gm_table_requests"):
                db.execute(f"DROP TABLE {table}")
            db.execute("""CREATE TABLE gm_sheet_drafts(
                scope TEXT, campaign TEXT, revision INTEGER, token TEXT,
                player TEXT, answers TEXT, PRIMARY KEY(scope,campaign))""")
            db.execute("""CREATE TABLE gm_table_requests(
                scope TEXT, campaign TEXT, revision INTEGER, created REAL,
                token TEXT, tool TEXT, args TEXT, PRIMARY KEY(scope,campaign))""")
            db.execute(
                "INSERT INTO gm_sheet_drafts VALUES(?,?,?,?,?,?)",
                ("default", "port", 0, "abc", "", '["Mira"]'),
            )
            db.execute(
                "INSERT INTO gm_table_requests VALUES(?,?,?,?,?,?,?)",
                (
                    "default",
                    "bay",
                    0,
                    game._read("bay")["created_at"],
                    "old",
                    "gm_item",
                    '{"what":"Map","who":"June"}',
                ),
            )
            scope = c.transport.rich.forum(c.transport, "-1007", "72", 7).scope
            db.execute(
                "INSERT INTO gm_sheet_drafts VALUES(?,?,?,?,?,?)",
                (scope, "port", 0, "unknown", "", '["Anonymous"]'),
            )
    with bot() as c:
        game = c.app.registry.plugins["gm"].instance
        assert "3/5" in game.sheet_command("answer port abc Pilot", c.t)
        assert "Map" in game.table_command("apply bay old", c.t)
        token = set_scope(scope)
        try:
            game.gm_create("port", "Estuary", "Board the ferry", "Kai")
        finally:
            reset_scope(token)
        assert "1/5" in interview(c, 72)
        assert "1/5" in interview(c, 73)
        game.remove_dialogue({"scope": scope, "key": "port"})
        assert not game.db.execute(
            "SELECT 1 FROM gm_sheet_drafts WHERE scope=?", (scope,)
        ).fetchone()


def test_opening_another_game_does_not_move_the_forum_table(bot):
    with bot() as c:
        start(c)
        c.tap(c.t["btn_sit"])
        c.send(user=73)
        c.tap(c.b["open"], user=73)
        c.field(c.b["world"], "Observatory", user=73)
        c.field(c.b["premise"], "Find a chart", user=73)
        c.field(c.b["hero"], "Nova", user=73)
        c.tap(c.b["start"], user=73)
        assert "Kai" in c.send("wait 15 min")
        c.send(user=73)
        c.tap(next(label for label in c.buttons() if "Nova" in label), user=73)
        assert "Kai" in c.send("wait 15 min", user=73)
        states = [
            json.loads(row[0])
            for row in c.app.store.db.execute("SELECT world FROM gm_campaign")
        ]
        assert {s["name"]: s["turn"] for s in states} == {"Kai": 2, "Nova": 0}


def test_rollback_writer_can_neither_read_nor_clobber_member_drafts(bot):
    with bot() as c:
        start(c)
        pending = draft(c, 73, "Mira")
        forum = c.transport.rich.forum(c.transport, "-1007", "73", 7)
        db = c.app.store.db
        key, revision = db.execute(
            "SELECT campaign,revision FROM gm_campaign WHERE scope=?", (forum.scope,)
        ).fetchone()
        with db.transaction():
            db.execute(
                "INSERT OR REPLACE INTO gm_sheet_drafts(scope,campaign,revision,token,player,answers) "
                "VALUES(?,?,?,?,?,?)",
                ("default", key, 0, "old", "", "[]"),
            )
            db.execute(
                "INSERT OR REPLACE INTO gm_table_requests(scope,campaign,revision,created,token,tool,args) "
                "VALUES(?,?,?,?,?,?,?)",
                ("default", key, 0, 0.0, "old", "gm_item", "{}"),
            )
            address = forum.scope, key
            assert not db.execute(
                "SELECT answers FROM gm_sheet_drafts WHERE scope=? AND campaign=?",
                address,
            ).fetchone()
            db.execute(
                "INSERT OR REPLACE INTO gm_sheet_drafts(scope,campaign,revision,token,player,answers) "
                "VALUES(?,?,?,?,?,?)",
                (*address, revision, "old", "", "[]"),
            )
        assert c.t["sheet_added"] in c.send(button=pending, user=73)


def battle(c):
    from ely.core.scope import reset_scope, set_scope

    start(c)
    c.send(button=draft(c, 73, "Mira"), user=73)
    select(c, 73, "Mira")
    c.tap(c.t["btn_sit"], user=73)
    select(c, 72, "Kai")
    scope, key = c.app.store.db.execute("SELECT scope, campaign FROM gm_campaign").fetchone()
    token = set_scope(scope)
    try:
        gm = c.app.registry.plugins["gm"].instance
        gm.panel_action(key, world(c)["turn"], "enemy_add", {"name": "Guard", "hp": 50, "damage": "d2"})
        gm.panel_action(key, world(c)["turn"], "combat_start", {"order": ["Kai", "Guard", "Mira"]})
    finally:
        reset_scope(token)


def test_forum_combat_does_not_take_another_participants_turn(bot):
    with bot() as c:
        battle(c)
        before = world(c)
        assert before["initiative"][0] == "Kai"
        c.send("I attack Guard", user=73)
        assert world(c) == before
        assert "Mira" in open_table(c, 73)
        assert c.t["btn_pass"] not in c.buttons()
        assert not any(label.startswith(c.t["btn_attack"]) for label in c.buttons())


def test_forum_combat_keeps_the_sheet_through_enemy_turn_and_restart(bot):
    with bot() as c:
        battle(c)
        open_table(c, 72)
        attack = next(label for label in c.buttons() if label.startswith(c.t["btn_attack"]))
        c.tap(attack)
        assert world(c)["initiative"][0] == "Guard"
        assert world(c)["history"][-1]["actor"] == "Kai"
        assert c.t["btn_counter"] not in c.buttons()
        assert c.t["btn_pass"] not in c.buttons()
    with bot() as c:
        open_table(c, 73)
        c.tap(c.t["btn_counter"], user=73)
        assert world(c)["initiative"][0] == "Mira"
        skip = c.buttons()[c.t["btn_pass"]]
        before = world(c)
        c.send(button=skip, user=72)
        assert world(c) == before
        c.send(button=skip, user=73)
        assert world(c)["initiative"][0] == "Kai"
        assert c.t["btn_pass"] not in c.buttons()
        after = world(c)
        c.send(button=skip, user=73)
        assert world(c) == after
        open_table(c, 72)
        assert c.t["btn_pass"] in c.buttons()


def test_forum_hero_change_invalidates_buttons_even_without_a_new_turn(bot):
    with bot() as c:
        battle(c)
        open_table(c, 72)
        skip = c.buttons()[c.t["btn_pass"]]
        before = world(c)
        select(c, 72, "Mira")
        assert c.t["btn_pass"] not in c.buttons()
        assert c.t["stale"] in c.send(button=skip)
        assert world(c) == before
    with bot() as c:
        assert "Mira" in open_table(c, 72)
        assert c.t["btn_pass"] not in c.buttons()
        select(c, 72, "Kai")
        assert c.t["btn_pass"] in c.buttons()


def shared_table_with_ada(c):
    from ely.core.scope import reset_scope, set_scope

    start(c)
    c.send(button=draft(c, 73, "Mira"), user=73)
    select(c, 73, "Mira")
    c.tap(c.t["btn_sit"], user=73)
    select(c, 72, "Kai")
    scope, key = c.app.store.db.execute("SELECT scope, campaign FROM gm_campaign").fetchone()
    token = set_scope(scope)
    try:
        c.app.registry.plugins["gm"].instance.gm_npc(key, "Ada")
    finally:
        reset_scope(token)


def test_only_forum_owner_can_change_emotions(bot):
    with bot() as c:
        shared_table_with_ada(c)
        before = world(c)
        c.send("Emotion Ada: calm | 1h", user=73)
        assert world(c) == before
        c.send("Emotion Ada: calm | 1h", user=72)
        marked = world(c)
        assert marked["npcs"]["Ada"]["emotions"][0]["text"] == "calm"
        c.send("Nearby emotions: —", user=73)
        assert world(c) == marked
        c.send("Emotion Ada: -", user=72)
        assert "emotions" not in world(c)["npcs"]["Ada"]


def test_only_forum_owner_can_clear_witness_notes(bot):
    with bot() as c:
        shared_table_with_ada(c)
        c.send("Ada knows: Bell", user=72)
        before = world(c)
        assert before["ledger"]["знает"]["Ada"]
        c.send("Ada knows: -", user=73)
        assert world(c) == before
        c.send("Ada knows: -", user=72)
        assert "Ada" not in world(c)["ledger"].get("знает", {})


def test_only_forum_owner_can_change_quotes(bot):
    with bot() as c:
        shared_table_with_ada(c)
        before = world(c)
        c.send("Quote Ada: Wait here", user=73)
        assert world(c) == before
        c.send("Quote Ada: Wait here", user=72)
        marked = world(c)
        assert marked["npcs"]["Ada"]["quotes"][0]["text"] == "Wait here"
        c.send("Nearby quotes: —", user=73)
        assert world(c) == marked
        c.send("Quote Ada: -", user=72)
        assert "quotes" not in world(c)["npcs"]["Ada"]


def test_only_forum_owner_can_change_trips(bot):
    with bot() as c:
        shared_table_with_ada(c)
        before = world(c)
        c.send("NPC Ada: activity: away for 2 days", user=73)
        assert world(c) == before
        c.send("NPC Ada: activity: away for 2 days", user=72)
        marked = world(c)
        assert marked["absent"]["Ada"]["until"] - marked["absent"]["Ada"]["since"] == 2880
        c.send("Activity Ada: back home", user=73)
        assert world(c) == marked
        c.send("Activity Ada: back home", user=72)
        assert "Ada" not in world(c).get("absent", {})


def test_only_forum_owner_can_change_introductions(bot):
    with bot() as c:
        shared_table_with_ada(c)
        before = world(c)
        c.send("NPC Lea: appearance: blue scarf", user=73)
        assert world(c) == before
        c.send("NPC Lea: appearance: blue scarf", user=72)
        marked = world(c)
        assert not marked["npcs"]["Lea"]["meeting"]["hero_knows"]
        c.send("Nearby introductions: both", user=73)
        assert world(c) == marked
        c.send("Nearby introductions: both", user=72)
        assert "meeting" not in world(c)["npcs"]["Lea"]


def test_only_forum_owner_can_write_attitude(bot):
    with bot() as c:
        shared_table_with_ada(c)
        before = world(c)
        c.send("Contact Ada: +45, map", user=73)
        assert world(c) == before
        c.send("Contact Ada: +45, map", user=72)
        marked = world(c)
        assert marked["npcs"]["Ada"]["trust"] == 1.5
        c.send("NPC Ada: -20", user=73)
        assert world(c) == marked
        c.send("NPC Ada: -20", user=72)
        assert world(c)["npcs"]["Ada"]["trust"] == -0.5


def test_only_forum_owner_can_write_forms_of_address(bot):
    with bot() as c:
        shared_table_with_ada(c)
        before = world(c)
        c.send("Address Ada: Beacon | Pilot", user=73)
        assert world(c) == before
        c.send("Address Ada: Beacon | Captain", user=72)
        assert world(c)["npcs"]["Ada"]["address"] == {"to_contact": "Beacon", "to_hero": "Captain"}
