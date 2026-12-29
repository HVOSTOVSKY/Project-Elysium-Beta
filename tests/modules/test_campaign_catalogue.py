"""Campaign catalogue changes through the bound tools, review and saved games."""

import json

import pytest
from test_campaign_tools import command, create, send
from test_campaign_tools import gm as gm

from ely.kernel.contracts import validate_tool_args


def test_update_equipped_item_for_all_owners_then_restart_and_rewind(gm, tmp_path):
    party = gm.for_campaign("port")
    gm.gm_hero("port", "pilot", "Mira")
    party.gm_thing(
        "Opal", "Cloudy", "neck", True, False, "mind=1; spirit=-1", "clothes", "Iris"
    )
    party.gm_item("Opal", "Mira")
    for who in ("Mira", "Iris"):
        party.gm_wear(who, "Opal")
    other = gm._read("hill")
    before = gm._read("port")
    party.gm_thing("opal", about="Clear", effects="ум: 2; spirit: ; warmth: +1")
    after = gm._read("port")
    assert after["turn"] == before["turn"] + 1
    assert after["things"] == {
        **before["things"],
        "Opal": {
            **before["things"]["Opal"],
            "about": "Clear",
            "effects": {"ум": 2, "тепло": 1},
        },
    }
    for who in ("Iris", "Mira"):
        bonus = json.loads(party.gm_bonuses(who))
        assert (bonus["ум"], bonus["дух"], bonus["тепло"]) == (2, 0, 1)
        with pytest.raises(ValueError):
            party.gm_wear(who, "Opal", on=False)
    assert gm._read("port") == after and gm._read("hill") == other
    restarted = create(tmp_path / "test.db", None)
    try:
        assert restarted._read("port") == after
        restarted.rewind("port", after["turn"])
        assert restarted._read("port")["things"] == before["things"]
        assert json.loads(restarted.gm_bonuses("port", "Mira"))["дух"] == -1
    finally:
        restarted.db.close()


def test_review_updates_one_dose_only_after_confirmation(gm):
    gm.gm_thing("port", "Tonic", kind="consumable", effects="hp: 2", who="Iris")
    gm.gm_damage("port", "Iris", 6)
    before = gm._read("port")
    gm.ctx.llm.choose("gm_thing", item="TONIC", effects="mana=4; hp: 5", about="Fresh")
    page = send(gm, "table port Strengthen the tonic")
    assert "hp: 5" in page and gm._read("port") == before
    send(gm, command(page))
    state = gm._read("port")
    assert state["bag"] == before["bag"] and state["turn"] == before["turn"] + 1
    assert state["things"]["Tonic"]["effects"] == {"мана": 4, "хп": 5}
    gm.gm_thing("port", "tonic", who="Iris")
    gm.gm_use("port", "Iris", "  TONIC ")
    after = gm._read("port")
    assert after["hp"] == before["hp"] + 5
    assert after["bag"] == before["bag"]


@pytest.mark.parametrize(
    "item,slot",
    [
        ("тёплый плащ", "верхняя"),
        ("Short skirt", "низ"),
        ("冬のコート", "верхняя"),
        ("长裤", "низ"),
    ],
)
def test_infer_garment_slot_without_explicit_slot(gm, item, slot):
    gm.gm_thing("port", item, effects="тепло: 3")
    gm.gm_item("port", item, "Iris")
    gm.gm_wear("port", "Iris", item.swapcase())
    assert gm._read("port")["gear"][slot] == item
    assert json.loads(gm.gm_bonuses("port", "Iris"))["тепло"] == 3
    gm.gm_wear("port", "Iris", item, on=False)
    assert not json.loads(gm.gm_bonuses("port", "Iris")).get("тепло")


def test_describe_existing_garment_then_combine_negative_bonus(gm):
    gm.gm_item("port", "Плащ", "Iris", slot="верхняя")
    gm.gm_thing("port", "плащ", effects="тепло: 3")
    gm.gm_thing("port", "Юбка", effects="тепло: -1", who="Iris")
    gm.gm_wear("port", "Iris", "Юбка")
    assert json.loads(gm.gm_bonuses("port", "Iris"))["тепло"] == 2
    gm.gm_wear("port", "Iris", "Плащ", False)
    assert json.loads(gm.gm_bonuses("port", "Iris"))["тепло"] == -1


def test_slips_accepted_in_both_schemas_without_adding_fields(gm):
    args = {
        "kind": "шмот",
        "name": "Кожаная куртка",
        "removable": True,
        "slot": "верх",
        "who": "Iris",
    }
    params = gm.gm_item.__ely_tool__["params"]
    assert validate_tool_args(params, {"campaign": "port", **args}) == {
        "campaign": "port",
        "what": "Кожаная куртка",
        "slot": "верх",
        "who": "Iris",
    }
    gm.ctx.llm.choose("gm_item", **args)
    page = send(gm, "table port Give Iris a jacket")
    schema = next(
        t["function"]["parameters"]
        for t in gm.ctx.llm.calls[-1][1]
        if t["function"]["name"] == "gm_item"
    )
    assert "x-ignore" not in schema and "kind" not in schema["properties"]
    send(gm, command(page))
    assert gm._read("port")["gear"]["верх"] == "Кожаная куртка"
    with pytest.raises(TypeError):
        validate_tool_args(params, {"campaign": "port", **args, "unknown": 1})


def test_reject_incompatible_changes_and_rollback_overflow(gm):
    gm.gm_thing("port", "Ward", slot="hand", who="Iris", removable=False)
    gm.gm_wear("port", "Iris", "Ward")
    gm.gm_thing("port", "Permit", kind="document", who="Iris")
    for _ in range(8):
        gm.gm_item("port", "Mint", "Iris")
    before = gm._read("port")
    for item, kwargs in [
        ("ward", {"slot": "head"}),
        ("Ward", {"kind": "food"}),
        ("Ward", {"effects": "hp: 4; хп:"}),
        ("Ward", {"effects": "oops:"}),
        ("Permit", {"slot": "neck"}),
        ("Permit", {"effects": "hp: 4"}),
        ("Mint", {"who": "Iris", "about": "Extra"}),
        ("bandage", {"effects": "hp: 300"}),
        ("ration", {"effects": "mana: -2"}),
    ]:
        with pytest.raises(ValueError):
            gm.gm_thing("port", item, **kwargs)
        assert gm._read("port") == before


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_shared_change_warning_before_confirm_and_after_reopen(gm, lang):
    from ely.i18n import pack

    gm.gm_thing("port", "Charm", slot="neck", who="Iris", effects="mind=1")
    gm.gm_wear("port", "Iris", "Charm")
    before = gm._read("port")
    gm.ctx.llm.choose("gm_thing", name="charm", effects="spirit=1")
    page = send(gm, "table port Upgrade the charm", lang)
    warning = pack(lang)["game"]["table_shared_item"]
    assert warning in page and "Charm" in page
    assert warning in send(gm, "table port", lang)
    assert gm._read("port") == before
    send(gm, command(page, "discard"), lang)
    gm.ctx.llm.choose("gm_thing", name="Charm", who="Iris")
    assert warning not in send(gm, "table port Another one", lang)
    assert gm._read("port") == before


@pytest.mark.parametrize("item", ["Spring", "Address", "Pass", "Coat of arms", "ключ"])
def test_no_implicit_wearable_from_a_substring(gm, item):
    gm.gm_thing("port", item, who="Iris")
    assert not gm._read("port")["things"][item]["slot"]


def test_ambiguous_legacy_spelling_requires_an_exact_match(gm):
    state = gm._read("port")
    state["bag"].update({"Brew": 1, "brew": 1})
    gm.db.execute(
        "UPDATE gm_campaign SET world=? WHERE campaign='port'", (json.dumps(state),)
    )
    with pytest.raises(ValueError):
        gm.gm_thing("port", "BREW", effects="hp=2")
    assert gm._read("port") == state
    gm.gm_thing("port", "brew", kind="consumable", effects="hp=2")
    gm.gm_use("port", "Iris", "brew")
    assert gm._read("port")["bag"]["Brew"] == 1


def test_import_play_and_undo_effects_from_classic_save(tmp_path):
    import sqlite3
    from contextlib import closing

    from test_campaign_transfer import prepare

    from tools.import_campaign import transfer

    source = prepare(tmp_path)
    target = tmp_path / "game.sqlite"
    with closing(sqlite3.connect(source)) as db, db:
        db.executescript("""
            ALTER TABLE gm_things ADD COLUMN kind TEXT DEFAULT '';
            ALTER TABLE gm_things ADD COLUMN removable INTEGER DEFAULT 1;
            ALTER TABLE gm_heroes ADD COLUMN mana INTEGER DEFAULT 1;
            ALTER TABLE gm_heroes ADD COLUMN mana_max INTEGER DEFAULT 8;
            ALTER TABLE gm_heroes ADD COLUMN needs TEXT DEFAULT '{"голод":70}';
            INSERT INTO gm_things VALUES
                ('p','Tonic','','{"hp":3,"мана":4,"unused":"hidden"}','расходник',1),
                ('p','Lunch','','{"satiety":32}','еда',1),
                ('p','Шарф','','{"тепло":2,"spirit":-1}','шмот',0),
                ('other','Tonic','','{"hp":100}','расходник',1);
            UPDATE gm_heroes SET items='["tonic","Lunch"]', worn='["Coat","шарф","Boots"]'
                WHERE name='Iris';
        """)
    original = source.read_bytes()
    preview = transfer(source, target, "p", "bay")
    assert not target.exists()
    report = transfer(source, target, "p", "bay", apply=True)
    assert original == source.read_bytes()
    for stats in (preview, report):
        assert stats["item_effects"] == 6 and stats["skipped_item_effects"] == 1
        assert stats["worn_items"] == 3
    game = create(target, None)
    try:
        state = game._read("bay")
        assert "hidden" not in str(state) and "unused" not in str(state)
        assert set(state["gear"].values()) == {"Coat", "Шарф", "Boots"}
        assert state["bag"]["Tonic"] == 1 and "tonic" not in state["bag"]
        with pytest.raises(ValueError):
            game.gm_wear("bay", "Iris", "Шарф", False)
        stats = json.loads(game.gm_bonuses("bay", "Iris"))
        assert (stats["ум"], stats["дух"], stats["тепло"]) == (1, -1, 2)
        game.gm_use("bay", "Iris", "TONIC")
        game.gm_use("bay", "Iris", "Lunch")
        hero = game._read("bay")
        assert (hero["hp"], hero["mana"], hero["needs"]["голод"]) == (17, 5, 38)
        game.rewind("bay", hero["turn"])
        assert game._read("bay")["needs"]["голод"] == 70
    finally:
        game.db.close()


@pytest.mark.parametrize(
    "effects", [{"hp": True}, {"mana": 501}, {"hp": 1, "хп": 2}, {"ум": "2"}]
)
def test_invalid_effect_never_opens_destination(tmp_path, effects):
    import sqlite3
    from contextlib import closing

    from test_campaign_transfer import prepare

    from tools.import_campaign import transfer

    source = prepare(tmp_path)
    target = tmp_path / "game.sqlite"
    with closing(sqlite3.connect(source)) as db, db:
        db.execute("UPDATE gm_things SET effects=?", (json.dumps(effects),))
    with pytest.raises(ValueError):
        transfer(source, target, "p", "bay", apply=True)
    assert not target.exists()


@pytest.mark.parametrize("item", ["Cloak", "Плащ", "コート", "外套"])
def test_given_clothing_can_be_worn_without_describing_it_first(gm, item):
    gm.gm_item("port", item, "Iris")
    gm.gm_wear("port", "Iris", item)
    assert gm._read("port")["gear"]["верхняя"] == item
    gm.gm_wear("port", "Iris", item, False)
    assert gm._read("port")["bag"][item] == 1


@pytest.mark.parametrize("item", ["Key", "Паспорт", "通行证", "Potion", "Хлеб"])
def test_adding_a_slot_does_not_convert_protected_or_consumable_items(gm, item):
    gm.gm_item("port", item, "Iris")
    before = gm._read("port")
    with pytest.raises(ValueError):
        gm.gm_thing("port", item, slot="neck")
    with pytest.raises(ValueError):
        gm.gm_item("port", item, "Iris", slot="neck")
    assert gm._read("port") == before


def test_repeating_a_description_does_not_advance_world(gm):
    gm.gm_thing("port", "Locket", slot="neck", effects="spirit=1", who="Iris")
    before = gm._read("port")
    with pytest.raises(ValueError):
        gm.gm_thing("port", "LOCKET", effects="дух: +1")
    assert gm._read("port") == before


def test_sharing_a_slot_never_silently_unlocks_a_bound_item(tmp_path):
    import sqlite3
    from contextlib import closing

    from test_campaign_transfer import prepare

    from tools.import_campaign import transfer

    source = prepare(tmp_path)
    target = tmp_path / "game.sqlite"
    with closing(sqlite3.connect(source)) as db, db:
        db.executescript("""
            ALTER TABLE gm_things ADD COLUMN cursed INTEGER DEFAULT 0;
            INSERT INTO gm_things VALUES ('p','Cape','back','{}',0);
            UPDATE gm_heroes SET items='["Cloak"]', worn='["Coat","Cape"]' WHERE name='Iris';
        """)
    preview = transfer(source, target, "p", "bay")
    assert preview["worn_items"] == 1 and preview["unequipped_items"] == 1
    with closing(sqlite3.connect(source)) as db, db:
        db.execute("UPDATE gm_things SET cursed=1 WHERE name='Cape'")
    with pytest.raises(ValueError):
        transfer(source, target, "p", "bay", apply=True)
    assert not target.exists()


def test_legacy_unregistered_garment_can_be_equipped_without_giving_a_second_one(gm):
    state = gm._read("port")
    state["bag"]["Green cloak"] = 1
    gm.db.execute(
        "UPDATE gm_campaign SET world=? WHERE campaign='port'", (json.dumps(state),)
    )
    gm.gm_wear("port", "Iris", "green cloak")
    after = gm._read("port")
    assert after["gear"]["верхняя"] == "Green cloak" and not after["bag"]["Green cloak"]
