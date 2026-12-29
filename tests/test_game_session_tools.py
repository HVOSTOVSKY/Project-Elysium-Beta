"""Exercise the registered tools using real, isolated chat and session identities."""

import json
from contextlib import closing, contextmanager

import pytest
from test_workstation_port import prepare

from ely.app import App
from ely.core.scope import reset_scope, reset_session, set_scope, set_session
from ely.kernel.contracts import validate_tool_args


@contextmanager
def identity(scope="river", session="north"):
    chat = set_scope(scope)
    turn = set_session(session)
    try:
        yield
    finally:
        reset_session(turn)
        reset_scope(chat)


def call(app, name, /, **args):
    spec = app.registry.tools[name]
    return json.loads(spec.fn(**validate_tool_args(spec.params, args)))


@pytest.fixture
def app(tmp_path, monkeypatch):
    with closing(App(prepare(tmp_path, monkeypatch, "gm"))) as app, identity():
        yield app


def test_choose_table(app):
    gm = app.registry.plugins["gm"].instance
    gm.gm_create("Port West", "Harbour", "Find pilot", "Iris")
    gm.gm_create("Port East", "River", "Find pilot", "Kai")
    assert "gm_select" in app.registry.tools
    assert call(app, "gm_select", campaign="Port West")["campaign"] == "Port West"
    assert call(app, "gm_list")["selected"] == "Port West"
    with identity(session="south"):
        assert not call(app, "gm_list")["selected"]
        call(app, "gm_select", campaign="Port East")
    with identity(scope="other"):
        assert not call(app, "gm_list")["selected"]
        assert call(app, "gm_select", campaign="Port West")["error"] == "missing"
    assert call(app, "gm_list")["selected"] == "Port West"
    assert call(app, "gm_select", campaign="")["campaign"] == ""
    assert not call(app, "gm_list")["selected"]
    assert gm._read("Port East")["turn"] == gm._read("Port West")["turn"] == 0


def test_session_calls(app):
    gm = app.registry.plugins["gm"].instance
    for key in ("Port East", "Port West"):
        gm.gm_create(key, "Harbour", "Find the pilot", "Iris")
    assert "campaign" not in app.registry.tools["gm_item"].params["required"]
    assert (
        call(app, "gm_item", what="Compass", who="Iris")["error"] == "select_campaign"
    )
    call(app, "gm_select", campaign="Port West")
    call(app, "gm_item", what="Compass", who="Iris")
    call(app, "gm_hero", player="Pilot", name="Kai")
    call(app, "gm_body", who="Kai", parts="ankle:sprain")
    assert gm._read("Port West")["bag"]["Compass"] == 1
    assert gm._read("Port West")["heroes"]["Kai"]["injuries"]
    with identity(session="south"):
        assert call(app, "gm_sheet")["error"] == "select_campaign"
        call(app, "gm_select", campaign="Port East")
        call(app, "gm_title", title="Bay")
    assert gm._read("Port East")["turn"] == 1
    assert "Compass" not in gm._read("Port East")["bag"]
    assert call(app, "gm_party")["title"] != "Bay"
    assert call(app, "gm_select", campaign="Gone")["error"] == "missing"
    assert call(app, "gm_title", title="X")["error"] == "select_campaign"


def test_create_party(app):
    opened = call(app, "gm_party", title="Harbour Lights", tone="Quiet")
    assert opened.get("awaiting_hero"), opened
    listing = call(app, "gm_list")
    key = listing["selected"]
    assert key and listing["parties"][0]["key"] == key
    assert call(app, "gm_party")["title"] == "Harbour Lights"
    call(app, "gm_create", player="Blue", name="Iris", strong="mind", hp=15)
    assert call(app, "gm_sheet_show", who="Iris")["hp"] == 15
    with identity(session="south"):
        assert not call(app, "gm_list")["selected"]
        assert call(app, "gm_party")["error"] == "select_campaign"
    assert call(app, "gm_party", title="Harbour Lights")["error"] == "exists"
    assert len(call(app, "gm_list")["parties"]) == 1
    with identity(session=""):
        assert call(app, "gm_party", title="Second")["error"] == "session_required"
        assert not call(app, "gm_list")["selected"]
    assert len(call(app, "gm_list")["parties"]) == 1


def test_record_roll(app):
    gm = app.registry.plugins["gm"].instance
    gm.gm_create("west", "Harbour", "Find pilot", "Iris")
    assert "revision" not in call(app, "gm_roll", dice="2d6")
    call(app, "gm_select", campaign="west")
    result = call(app, "gm_roll", dice="2d6", who="Iris", why="Jump")
    assert result.get("revision") == 1
    assert gm._read("west")["rolls"] == [
        {k: v for k, v in result.items() if k != "revision"}
    ]
    assert gm._read("west")["history"][-1]["action"] == "gm_roll"


def test_discovery(app):
    def visible():
        banned = app.bus.emit("tools.hidden", names=[], session="north", scope="river")
        return set(app.registry.plugins["gm"].tools) - set(banned.get("names"))

    assert "gm_campaign_create" in visible()
    assert "gm_create" not in visible()
    call(app, "gm_campaign_create", campaign="P", world="Reef", hero="Iris")
    assert "gm_select" in visible()
    assert "gm_item" not in visible()
    assert "gm_campaign_item" in visible()
    call(app, "gm_select", campaign="P")
    assert {"gm_item", "gm_create", "gm_attack"} <= visible()
    assert "gm_campaign_attack" not in visible()
    assert "gm_campaign_portrait" in visible()


def test_selection_survives_restart_but_not_replacement(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm")
    with identity(), closing(App(cfg)) as app:
        gm = app.registry.plugins["gm"].instance
        gm.gm_create("pier", "Reef", "Leave port", "Iris")
        call(app, "gm_select", campaign="pier")
    with identity(), closing(App(cfg)) as app:
        assert call(app, "gm_list")["selected"] == "pier"
        gm = app.registry.plugins["gm"].instance
        gm.db.execute("DELETE FROM gm_campaign WHERE scope='river' AND campaign='pier'")
        gm.gm_create("pier", "New reef", "Leave port", "Kai")
        assert (
            call(app, "gm_item", who="Kai", what="Book")["error"] == "select_campaign"
        )
        assert gm._read("pier")["turn"] == 0


def test_tool_schemas(app):
    from inspect import signature

    gm = app.registry.plugins["gm"].instance
    table = gm.for_campaign("river")
    methods = {k: v for k, v in vars(type(table)).items() if k.startswith("gm_")}
    assert len(methods) == 42
    for key in methods:
        spec = app.registry.tools[key]
        params = signature(getattr(table, key)).parameters
        schema = spec.function_schema()["function"]["parameters"]
        assert list(schema["properties"]) == list(params), key
        assert schema["required"] == [
            n for n, p in params.items() if p.default is p.empty
        ]
        assert all(
            v.get("default") == params[k].default
            for k, v in schema["properties"].items()
            if params[k].default is not params[k].empty
        )
        with pytest.raises(TypeError):
            validate_tool_args(spec.params, {"campaign": "other"})
        if key != "gm_roll":
            explicit = app.registry.tools["gm_campaign_" + key[3:]]
            assert "campaign" in explicit.params["required"]
            assert spec.risk == explicit.risk
    assert list(app.registry.tools["gm_party"].params["properties"]) == [
        "title",
        "tone",
    ]


def test_explicit_tools_keep_selection(app):
    for key in ["pier", "beach"]:
        call(app, "gm_campaign_create", campaign=key, hero="Iris")
    call(app, "gm_select", campaign="pier")
    call(app, "gm_campaign_item", campaign="beach", who="Iris", what="Key")
    assert call(app, "gm_state", campaign="beach")["bag"]["Key"] == 1
    assert "Key" not in call(app, "gm_party")["bag"]
    assert call(app, "gm_list")["selected"] == "pier"
    with pytest.raises(TypeError):
        call(app, "gm_item", campaign="beach", who="Iris", what="Key")
    with pytest.raises(TypeError):
        call(app, "gm_portrait", who="Iris", render=True)
    assert call(app, "gm_state", campaign="beach")["bag"]["Key"] == 1


def test_agent_flow(app, monkeypatch):
    from ely.core.llm import Reply, ToolCall

    sent = []
    steps = [
        ("gm_party", {"title": "Harbour Lights"}),
        ("gm_create", {"player": "Blue", "name": "Iris", "hp": 15}),
        ("gm_sheet_show", {"who": "Iris"}),
    ]

    def chat(messages, tools=None, **kwargs):
        names = {t["function"]["name"] for t in tools or []}
        sent.append(names)
        idx = len(sent) - 1
        if idx >= len(steps) or steps[idx][0] not in names:
            return Reply(content="В гавани тихо.", finish="stop")
        key, args = steps[idx]
        return Reply(tool_calls=[ToolCall(str(idx), key, args)], finish="tool_calls")

    monkeypatch.setattr(app.llm, "chat", chat)
    monkeypatch.setattr(app.llm, "count", lambda text: len(text) // 3)
    with (
        closing(app.agent(session_id="north", scope="river")) as player,
        closing(app.agent(session_id="south", scope="river")) as other,
    ):
        player.ask(
            "Начни партию Harbour Lights с героем Iris игрока Blue и открой лист."
        )
        assert len(sent) >= 2 and "gm_create" in sent[1]
        assert len(sent) >= 4 and "gm_sheet_show" in sent[2]
        assert "gm_sheet_show" not in other.active
    listing = call(app, "gm_list")
    assert len(listing["parties"]) == 1
    assert call(app, "gm_sheet_show", who="Iris")["hp"] == 15


def test_contact_identity_survives_updates(app):
    call(app, "gm_party", title="City")
    call(app, "gm_create", player="Reader", name="Iris")
    contact = "Торговец Дроок"
    call(app, "gm_npc", name=contact, who="лавочник", place="Порт", faction="Гильдия",
         attitude=10, notes="одолжил меч")
    call(app, "gm_npc", name=contact.lower(), attitude=25)
    call(app, "gm_npc", name=contact.upper(), attitude=-15, place="Цирта")
    rows = call(app, "gm_npcs")
    assert [n for n in rows if n.casefold() == contact.casefold()] == [contact]
    merchant = rows[contact]
    assert merchant["attitude_points"] == 20
    assert merchant["location"] == "Цирта"
    assert merchant["role"] == "лавочник" and merchant["notes"] == "одолжил меч"
    assert merchant["faction"] == "Гильдия"
    call(app, "gm_npc", name="Мира Ли", attitude=-80)
    call(app, "gm_npc", name="Мира Ким", attitude=10)
    call(app, "gm_npc", name="Мира", attitude=5)
    call(app, "gm_npc", name="МИРА ЛИ", attitude=-90)
    rows = call(app, "gm_npcs")
    assert [rows[k]["attitude_points"] for k in ("Мира Ли", "Мира Ким", "Мира")] == [-100, 10, 5]
    with pytest.raises(ValueError):
        call(app, "gm_npc", name="IRIS")
    assert call(app, "gm_npcs") == rows


def test_places_merge_and_travel_by_full_name(app):
    gm = app.registry.plugins["gm"].instance
    gm.gm_create("bay", "Bay", "Find a ship", "Iris")
    call(app, "gm_select", campaign="bay")
    start = call(app, "gm_places")["here"]
    square = "Рыночная площадь"
    call(app, "gm_place", name=start, ways=square + " @ 7m")
    call(app, "gm_place", name=square, about="брусчатка", ways="Башня, Переулок", been=True)
    updated = call(app, "gm_place", name=square.upper(), ways="башня, Таверна, ТАВЕРНА")
    places = call(app, "gm_places")
    assert [n for n in places["known"] if n.casefold() == square.casefold()] == [square]
    assert square in updated["result"]
    row = places["map"][square]
    assert row["visited"] and row["about"] == "брусчатка"
    assert row["exits"] == ["Башня", "Переулок", "Таверна"]
    assert call(app, "gm_place", name="башня", about="часы")["result"]["Башня"]["about"] == "часы"
    with pytest.raises(ValueError):
        call(app, "gm_place", name=square, ways=square.upper())
    revision = json.loads(gm.gm_state("bay"))["revision"]
    result = json.loads(gm.gm_act("bay", "travel " + square.lower(), revision))
    assert result["location"] == square
    assert result["history"][-1]["elapsed_minutes"] == 7
    assert json.loads(gm.gm_act("bay", "travel БАШНЯ", revision + 1))["location"] == "Башня"


def test_resource_limits_follow_the_selected_hero(app):
    gm = app.registry.plugins["gm"].instance
    gm.gm_create("bay", "Quay", "Cross the river", "Iris")
    call(app, "gm_select", campaign="bay")
    call(app, "gm_hero", player="Reader", name="Kai")
    call(app, "gm_body", who="Kai", parts="height:short;eyes:gray;hair:brown")
    call(app, "gm_body", who="Kai", parts="hair:red;eyes:")
    call(app, "gm_resources", who="Kai", money=20, mana=5, mana_max=10, fame=3, status="visitor")
    call(app, "gm_resources", who="Kai", money=-5)
    actor = call(app, "gm_sheet_show", who="Kai")
    assert actor["conditions"] == {"height": "short", "hair": "red"}
    assert actor["coins"] == 15 and actor["status"] == "visitor"
    call(app, "gm_resources", who="Kai", mana=99)
    assert call(app, "gm_sheet_show", who="Kai")["mana"] == 10
    call(app, "gm_resources", who="Kai", mana_max=4)
    assert call(app, "gm_sheet_show", who="Kai")["mana"] == 4
    call(app, "gm_resources", who="Kai", money=-999, mana=-99, fame=-10)
    actor = call(app, "gm_sheet_show", who="Kai")
    assert actor["coins"] == actor["mana"] == actor["fame"] == 0
    assert actor["status"] == "visitor"
    assert call(app, "gm_sheet_show", who="Iris")["coins"] == 12


def test_resource_charge_uses_only_the_named_heroes_card(app):
    gm = app.registry.plugins["gm"].instance
    gm.gm_create("bay", "Quay", "Cross the river", "Iris")
    call(app, "gm_select", campaign="bay")
    call(app, "gm_hero", player="Pilot", name="Kai")
    deposit = json.loads(gm.gm_act("bay", "deposit 10", 1))
    assert deposit["coins"] == 2 and deposit["simulation"]["account"] == 10
    call(app, "gm_resources", who="Kai", money=-7, mana=4)
    assert call(app, "gm_sheet_show", who="Kai")["mana"] == 4
    call(app, "gm_resources", who="Iris", money=-7)
    after = json.loads(gm.actor_state("bay", "Iris"))
    assert after["coins"] == 0 and after["simulation"]["account"] == 5
    assert after["payments"][-1]["amount"] == -7
    call(app, "gm_resources", who="Iris", money=-12)
    last = json.loads(gm.actor_state("bay", "Iris"))
    assert last["coins"] == last["simulation"]["account"] == last["debt"] == 0
    assert last["payments"][-1]["amount"] == -5
    gm.rewind("bay", last["revision"], steps=1)
    restored = json.loads(gm.actor_state("bay", "Iris"))
    assert restored["simulation"]["account"] == 5 and restored["payments"] == after["payments"]
