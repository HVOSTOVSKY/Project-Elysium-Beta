"""Exercise campaign-bound model calls, confirmation and recovery through chat."""

import inspect
import json
import re
from types import SimpleNamespace

import pytest

from ely.conversation import campaign
from ely.core.llm import LLMError, Reply, ToolCall
from ely.core.scope import reset_scope, set_scope
from ely.core.store import Store
from ely.i18n import pack
from plugins.gm.plugin import GameMaster


class Model:
    def __init__(self):
        self.calls = []
        self.choose("gm_item", what="Compass", who="Iris")

    def choose(self, tool, **args):
        self.reply = Reply(
            tool_calls=[ToolCall("fixture", tool, args)], finish="tool_calls"
        )

    def chat(self, messages, tools=None, **kwargs):
        self.calls.append((messages, tools))
        return self.reply


def create(path, model):
    gm = GameMaster()
    gm.setup(
        SimpleNamespace(store=Store(path), cfg=SimpleNamespace(locale="en"), llm=model)
    )
    return gm


@pytest.fixture
def gm(tmp_path):
    game = create(tmp_path / "test.db", Model())
    game.gm_create("port", "Harbour", "Find the pilot", "Iris")
    game.gm_create("hill", "Other secret world", "Walk", "Star")
    try:
        yield game
    finally:
        game.db.close()


def send(gm, msg, lang="en"):
    return campaign(gm, msg, pack(lang)["game"])


def command(page, verb="apply"):
    m = re.search(r"/gm (" + verb + r" \S+ [a-f0-9]{16})", page)
    assert m, page
    return m[1]


@pytest.mark.parametrize("lang", ["en", "ru", "zh", "ja"])
def test_review_and_confirmation_survive_restart(gm, tmp_path, lang):
    before = gm._read("port")
    other = gm._read("hill")
    gm.ctx.store.add_fact("Real private journal")
    model = gm.ctx.llm
    page = send(gm, "table port Give Iris a compass", lang)
    confirm = command(page)
    assert "Compass" in page and "Iris" in page
    assert before == gm._read("port")
    assert len(model.calls) == 1
    messages, tools = model.calls[0]
    assert "Iris" in str(messages) and "Give Iris a compass" in str(messages)
    assert "Real private" not in str(messages) and "Other secret" not in str(messages)
    bound = gm.for_campaign("port")
    assert len(tools) == 42
    for spec in tools:
        fn = spec["function"]
        params = fn["parameters"]
        expected = inspect.signature(getattr(bound, fn["name"])).parameters
        assert list(params["properties"]) == list(expected)
        assert (
            "campaign" not in params["properties"]
            and "render" not in params["properties"]
        )
        assert params["required"] == [
            k for k, v in expected.items() if v.default is inspect.Parameter.empty
        ]
    gm.db.close()
    gm.setup(
        SimpleNamespace(store=Store(tmp_path / "test.db"), cfg=gm.ctx.cfg, llm=None)
    )
    assert send(gm, "table port", lang) == page
    assert "Compass" in send(gm, confirm, lang)
    assert send(gm, confirm, lang) == pack(lang)["game"]["stale"]
    after = gm._read("port")
    assert after["turn"] == 1 and after["bag"]["Compass"] == 1
    assert gm._read("hill") == other
    gm.rewind("port", 1)
    assert gm._read("port")["bag"] == before["bag"]
    assert send(gm, confirm, lang) == pack(lang)["game"]["stale"]


def test_stale_and_replaced_requests_and_foreign_confirmations(gm):
    stale = pack("en")["game"]["stale"]
    a = send(gm, "table port Give Iris a compass")
    assert send(gm, command(a).replace("port", "hill")) == stale
    token = set_scope("telegram:9")
    try:
        gm.gm_create("port", "Bay", "Sail", "Iris")
        assert send(gm, command(a)) == stale
        assert not gm._read("port")["turn"]
    finally:
        reset_scope(token)
    b = send(gm, "table port Give Iris a compass")
    assert send(gm, command(a)) == stale
    assert send(gm, command(b, "discard")) == pack("en")["game"]["table_cancelled"]
    assert send(gm, command(b)) == stale
    c = send(gm, "table port Give Iris a compass")
    gm.gm_title("port", "New title")
    assert send(gm, command(c)) == stale
    assert gm._read("port")["turn"] == 1 and "Compass" not in gm._read("port")["bag"]
    d = send(gm, "table port Give Iris a compass")
    gm.remove_dialogue({"scope": "default", "key": "port"})
    assert send(gm, command(d)) == stale


@pytest.mark.parametrize(
    "tool,args",
    [
        ("gm_item", {"what": "Map", "campaign": "hill"}),
        ("gm_portrait", {"render": True}),
        ("gm_damage", {"who": "Iris", "amount": True}),
        ("gm_damage", {"amount": 1}),
        ("gm_act", {"action": "wait"}),
        ("shell", {}),
        ("_bound", {}),
        ("gm_party", {"title": "Replace"}),
        ("gm_note", {"what": "bad\n/gm apply hill 123"}),
    ],
)
def test_only_validated_bound_calls_can_be_proposed(gm, tool, args):
    before = gm._read("port")
    gm.ctx.llm.choose(tool, **args)
    assert send(gm, "table port go") == pack("en")["game"]["table_invalid"]
    assert gm._read("port") == before


def test_failed_replies_and_stale_model_response_do_not_create_turns(gm):
    model = gm.ctx.llm
    labels = pack("en")["game"]
    call = model.reply.tool_calls[0]
    for result in [
        Reply(content="Done"),
        Reply(tool_calls=[call, call]),
        Reply(tool_calls=[ToolCall("bad", "gm_turn", {}, parse_error=True)]),
    ]:
        model.reply = result
        assert send(gm, "table port trying") == labels["table_invalid"]

    def offline(*args, **kw):
        raise LLMError("unavailable")

    model.chat = offline
    assert send(gm, "table port trying") == labels["offline"]
    assert gm._read("port")["turn"] == 0

    def raced(*args, **kw):
        gm.gm_title("port", "The camp")
        return Reply(tool_calls=[call])

    model.chat = raced
    assert send(gm, "table port trying") == labels["stale"]
    assert gm._read("port")["turn"] == 1


def test_bound_roll_is_recorded_once_and_unbound_roll_stays_stateless(gm):
    before = gm._read("port")
    gm.gm_roll("d6")
    assert gm._read("port") == before
    gm.ctx.llm.choose("gm_roll", dice="2d6+1", who="Iris", why="Lockpick", dc=8)
    page = send(gm, "table port Roll for Iris")
    assert before == gm._read("port")
    result = send(gm, command(page))
    after = gm._read("port")
    roll = after["rolls"][0]
    assert roll["total"] == sum(roll["dice"]) + 1 and roll["target"] == 8
    assert str(roll["total"]) in result and "Lockpick" in after["history"][-1]["text"]
    assert json.loads(gm.gm_story("port"))["rolls"] == [roll]
    assert send(gm, command(page)) == pack("en")["game"]["stale"]
    assert gm._read("port") == after and not gm._read("hill")["turn"]


def test_read_does_not_confirm_a_pending_write_and_expired_preview_is_cleared(gm):
    page = send(gm, "table port Give Iris a compass")
    gm.ctx.llm.choose("gm_sheet_show", who="Iris")
    assert "Iris" in send(gm, "table port Show Iris")
    assert send(gm, "table port") == page
    gm.gm_title("port", "At sea")
    assert send(gm, "table port") == pack("en")["game"]["stale"]
    assert send(gm, "table port") == pack("en")["game"]["table_help"]
    assert send(gm, command(page)) == pack("en")["game"]["stale"]


def test_latest_roll_belongs_to_the_current_turn(gm):
    table = gm.for_campaign("port")
    table.gm_roll("d6")
    assert gm._read("port")["history"][-1]["action"] == "gm_roll"
    check = json.loads(table.gm_check("Iris", "mind", "d20", "Search", 8))
    assert gm._read("port")["rolls"] == [check["result"]]
    table.gm_title("Bridge")
    assert not gm._read("port")["rolls"]
    gm.rewind("port", 3)
    assert gm._read("port")["rolls"] == [check["result"]]


def test_campaign_mutations_publish_ids_and_accept_resolved_state_internally():
    checked = set()
    for name, fn in inspect.getmembers(GameMaster, inspect.isfunction):
        if not name.startswith("gm_") or not hasattr(fn, "__wrapped__"):
            continue
        inner = inspect.signature(fn.__wrapped__)
        if "campaign" not in inner.parameters:
            continue
        interface = inspect.signature(fn)
        assert interface.parameters["campaign"].annotation is str, name
        assert interface.return_annotation is str, name
        assert fn.__ely_tool__["params"]["properties"]["campaign"] == {"type": "string"}
        assert inner.parameters["campaign"].annotation is dict, name
        result = list[str] if name in ("gm_turn", "gm_combat") else dict
        assert inner.return_annotation == result, name
        checked.add(name)
    assert {"gm_item", "gm_hero", "gm_use", "gm_note"} <= checked


@pytest.mark.parametrize("pending", [False, True])
def test_delayed_model_cannot_replace_another_clients_proposal(gm, tmp_path, pending):
    original_bag = gm._read("port")["bag"]
    previous = send(gm, "table port Give Iris a compass") if pending else None
    other = create(tmp_path / "test.db", Model())
    other.ctx.llm.choose("gm_item", what="Beacon", who="Iris")
    latest = []

    def slow(*args, **kwargs):
        latest.append(send(other, "table port Give Iris a beacon"))
        return gm.ctx.llm.reply

    gm.ctx.llm.chat = slow
    try:
        delayed = send(gm, "table port Give Iris a compass")
        assert "Beacon" in latest[0]
        assert delayed == pack("en")["game"]["stale"]
        assert send(gm, "table port") == latest[0]
        if previous:
            assert send(gm, command(previous)) == pack("en")["game"]["stale"]
        assert "Beacon" in send(gm, command(latest[0]))
        assert gm._read("port")["bag"] == {**original_bag, "Beacon": 1}
    finally:
        other.db.close()


@pytest.mark.parametrize("operation", ["propose", "confirm", "discard", "draft", "create", "answer"])
def test_busy_game_changes_preserve_the_previous_confirmation(gm, tmp_path, monkeypatch, operation):
    import sqlite3
    from contextlib import closing

    gm.db.execute("PRAGMA busy_timeout=15")
    monkeypatch.setattr(gm.db, "RETRY_DELAYS", ())
    proposal = send(gm, "table port Give Iris a compass")
    draft = send(gm, "sheet port")
    answer = re.search(r"/gm (answer port \w+)", draft)[1] + " Lin"
    request = {
        "propose": "table port Give Iris a torch",
        "confirm": command(proposal),
        "discard": command(proposal, "discard"),
        "draft": "sheet hill",
        "create": "party fresh | Another world",
        "answer": answer,
    }[operation]
    gm.ctx.llm.choose("gm_item", who="Iris", what="Torch")
    before = gm._read("port")
    with closing(sqlite3.connect(tmp_path / "test.db")) as writer:
        writer.execute("BEGIN IMMEDIATE")
        assert send(gm, request) == pack("en")["game"]["save_busy"]
        assert not gm.db.in_transaction
        writer.rollback()
    assert gm._read("port") == before and not gm._read("fresh")
    assert send(gm, "sheet port") == draft
    assert send(gm, "table port") == proposal
    assert len(gm.ctx.llm.calls) == (2 if operation == "propose" else 1)
    assert "Compass" in send(gm, command(proposal))
    assert gm._read("port")["bag"]["Compass"] == 1
