"""Player inventory through the registry, the confirmed table and the shared panel."""

import json
from types import SimpleNamespace

import pytest
from test_campaign_tools import command, create, send
from test_campaign_tools import gm as gm

from ely.i18n import pack
from ely.kernel.contracts import validate_tool_args
from modules.communications.local_web.game import GameMixin


def client(gm):
    web = GameMixin()
    web.app = SimpleNamespace(
        registry=SimpleNamespace(plugins={"gm": SimpleNamespace(instance=gm)})
    )
    return web


@pytest.mark.parametrize(
    "tool,canonical,alias",
    [
        ("gm_thing", "name", "what"),
        ("gm_thing", "name", "item"),
        ("gm_item", "what", "name"),
        ("gm_item", "what", "item"),
        ("gm_item", "what", "thing"),
    ],
)
def test_original_names_survive_review_without_leaking_into_model_schema(
    gm, tool, canonical, alias
):
    params = getattr(gm, tool).__ely_tool__["params"]
    args = {"campaign": "port", "who": "Iris", alias: "Compass"}
    assert validate_tool_args(params, args) == {
        "campaign": "port",
        "who": "Iris",
        canonical: "Compass",
    }
    with pytest.raises(TypeError):
        validate_tool_args(params, {**args, canonical: "Other"})
    args.pop("campaign")
    gm.ctx.llm.choose(tool, **args)
    page = send(gm, "table port Give Iris a compass")
    assert "Compass" in page and gm._read("port")["turn"] == 0
    schema = next(
        t["function"]["parameters"]
        for t in gm.ctx.llm.calls[-1][1]
        if t["function"]["name"] == tool
    )
    assert "x-aliases" not in schema and alias not in schema["properties"]
    assert "Compass" in send(gm, command(page))
    assert gm._read("port")["bag"]["Compass"] == 1
    before = gm._read("port")
    gm.ctx.llm.choose(tool, **args, **{canonical: "Other"})
    assert send(gm, "table port Give another") == pack("en")["game"]["table_invalid"]
    assert gm._read("port") == before and not gm._read("hill")["turn"]


@pytest.mark.parametrize(
    "kind", ["ключ", "document", "weapon", "tool", "材料", "鍵", "item", "junk"]
)
def test_named_objects_cannot_be_spent_as_a_potion(gm, kind):
    gm.gm_thing("port", "Pass", kind=kind, about="Keep it", who="Iris")
    before = gm._read("port")
    with pytest.raises(ValueError):
        gm.gm_use("port", "Iris", "Pass")
    assert gm._read("port") == before
    row = next(
        x for x in client(gm).game_state("port")["hero"]["items"] if x["name"] == "Pass"
    )
    assert not row["usable"] and row["kind"] != "расходник"


def test_effects_follow_holder_cap_at_max_and_undo_one_unit(gm, tmp_path):
    gm.gm_hero("port", "pilot", "Mira", hp=12)
    gm.gm_resources("port", "Mira", mana=2, mana_max=6)
    gm.gm_damage("port", "Mira", 4)
    gm.gm_thing(
        "port", "Tonic", effects="хп: +6; мана: 5", kind="расходник", who="Mira"
    )
    gm.gm_item("port", "Tonic", who="Mira")
    before = gm._read("port")
    web = client(gm)
    view = web.game_state("port", "Mira")
    row = next(x for x in view["hero"]["items"] if x["name"] == "Tonic")
    assert row["usable"] and "+6" in row["effect"] and "+5" in row["effect"]
    args = {
        "party": "port",
        "hero": "Mira",
        "revision": view["revision"],
        "action": "use",
        "item": "Tonic",
    }
    web.game_act(args)
    with pytest.raises(ValueError):
        web.game_act(args)
    after = gm._read("port")
    mira = after["heroes"]["Mira"]
    assert (mira["hp"], mira["mana"], mira["bag"]["Tonic"]) == (12, 6, 1)
    assert after["hp"] == before["hp"] and after["bag"] == before["bag"]
    with_restart = create(tmp_path / "test.db", None)
    try:
        assert with_restart._read("port") == after
        with_restart.rewind("port", after["turn"])
        assert with_restart._read("port")["heroes"]["Mira"] == before["heroes"]["Mira"]
    finally:
        with_restart.db.close()


@pytest.mark.parametrize(
    "food,kind,effects,remaining",
    [
        ("Bread", "", "", 40),
        ("Rice", "food", "satiety=55", 25),
        ("おにぎり", "食べ物", "", 40),
        ("面包", "食物", "", 40),
        ("Хлеб", "еда", "сытость: 100", 0),
    ],
)
def test_food_reduces_only_hunger(gm, food, kind, effects, remaining):
    state = gm._read("port")
    state.update(needs={"голод": 80, "жажда": 30}, hunger=4)
    gm.db.execute(
        "UPDATE gm_campaign SET world=? WHERE campaign='port'", (json.dumps(state),)
    )
    gm.gm_thing("port", food, kind=kind, effects=effects, who="Iris")
    gm.gm_use("port", "Iris", food)
    after = gm._read("port")
    assert after["needs"]["голод"] == remaining and after["needs"]["жажда"] == 30
    assert not after["bag"][food]


def test_catalogue_grant_is_distinct_from_wearing_and_supports_effects(gm):
    gm.gm_thing(
        "port", "Pendant", slot="neck", kind="clothes", effects="mind=2,spirit=1"
    )
    gm.gm_item("port", "Pendant", "Iris")
    assert gm._read("port")["bag"]["Pendant"] == 1
    gm.gm_wear("port", "Iris", "Pendant")
    assert json.loads(gm.gm_bonuses("port", "Iris"))["ум"] == 2
    gm.gm_wear("port", "Iris", "Pendant", False)
    assert json.loads(gm.gm_bonuses("port", "Iris"))["ум"] == 0


@pytest.mark.parametrize(
    "bad", ["hp=5,хп=3", "hp: nope", "mana=999999", "mind=6", "hp:-3; unknown:2"]
)
def test_invalid_definition_never_records_a_turn(gm, bad):
    before = gm._read("port")
    with pytest.raises(ValueError):
        gm.gm_thing("port", "Potion", effects=bad, kind="consumable", who="Iris")
    assert gm._read("port") == before


def test_consumable_does_not_bypass_another_players_initiative(gm):
    gm.gm_hero("port", "pilot", "Mira", hp=12)
    gm.gm_thing("port", "Mint", kind="consumable", who="Mira", effects="hp: 5")
    gm.gm_enemy("port", "Guard")
    gm.gm_combat("port", "Iris,Guard,Mira")
    before = gm._read("port")
    with pytest.raises(ValueError):
        gm.gm_use("port", "Mira", "Mint")
    assert gm._read("port") == before


def test_extra_properties_do_not_turn_a_key_into_food_or_a_potion_into_gear(gm):
    before = gm._read("port")
    with pytest.raises(ValueError):
        gm.gm_thing("port", "Iron Key", kind="key", effects="hp: 5", who="Iris")
    with pytest.raises(ValueError):
        gm.gm_thing("port", "Tea", kind="food", slot="head", who="Iris")
    with pytest.raises(ValueError):
        gm.gm_thing("port", "Bad", kind="consumable", effects="тепло: 1", who="Iris")
    assert gm._read("port") == before


def test_modifiers_and_default_medicine_have_a_physical_effect(gm):
    from plugins.gm.seasonal import tier

    gm.gm_thing(
        "port", "Lining", slot="outer", effects="тепло: +2; mind: 1", who="Iris"
    )
    gm.gm_wear("port", "Iris", "Lining")
    assert tier(gm._read("port"), "Lining") == "cold"
    assert json.loads(gm.gm_bonuses("port", "Iris"))["тепло"] == 2
    gm.gm_damage("port", "Iris", 14)
    gm.gm_item("port", "Аптечка", "Iris")
    before = gm._read("port")
    gm.gm_use("port", "Iris", "Аптечка")
    assert gm._read("port")["hp"] == before["hp"] + 12


def test_stored_gear_can_never_be_consumed_by_disguising_its_type(gm):
    gm.gm_item("port", "Seal", "Iris", slot="neck")
    gm.gm_wear("port", "Iris", "Seal", False)
    before = gm._read("port")
    with pytest.raises(ValueError):
        gm.gm_use("port", "Iris", "Seal")
    assert gm._read("port") == before
