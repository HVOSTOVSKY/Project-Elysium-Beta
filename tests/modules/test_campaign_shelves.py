"""Exercise stock across stores, party members, narrative receipts and clock changes."""

import sqlite3
from contextlib import closing

import pytest
from test_campaign_broadcast import start
from test_campaign_employment import act, legacy, opened, view
from test_campaign_payers import records
from test_campaign_scene_inventory import scene, store

from tools.import_campaign import transfer


def shelf(gm, who="Iris"):
    return gm.panel_offers(view(gm, who))["shop_card"]["goods"]


def test_shared_stock_reopens_once_and_rewinds(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        store(gm)
        act(gm, "shop Market")
        paid = act(gm, "purchase Atlas")
        assert shelf(gm, "Kai") == []
        assert paid["bag"]["Atlas"] == 1
        act(gm, "purchase Atlas", reject=True)
        gm.rewind("bay", paid["revision"])
        assert shelf(gm) == [{"item": "Atlas", "price": "4"}]
        act(gm, "purchase Atlas")
    with opened(tmp_path) as gm:
        assert shelf(gm) == []
        morning = act(gm, "wait 24", "Kai")
        assert "Atlas" in morning["last"]
        assert shelf(gm) == [{"item": "Atlas", "price": "4"}]
        gm.rewind("bay", morning["revision"])
        assert shelf(gm) == []
        act(gm, "wait 24")
        assert shelf(gm) == [{"item": "Atlas", "price": "4"}]


@pytest.mark.parametrize(
    "lang,prose",
    [
        ("en", "Ada bought you the Atlas for 77."),
        ("ru", "Ada купила тебе Atlas за 77."),
        ("ja", "AdaがあなたにAtlasを77で買った。"),
        ("zh", "Ada花了77给你买了Atlas。"),
    ],
)
def test_payer_cannot_duplicate_sold_listing_for_a_second_hero(tmp_path, lang, prose):
    with opened(tmp_path, lang) as gm:
        start(gm)
        store(gm)
        gm.gm_npc("bay", "Ada", card="wallet: 20")
        act(gm, "shop Market")
        gm.gm_mode("bay", "narrated")
        scene(gm, prose)
        assert shelf(gm) == []
        reply = scene(gm, prose, "Iris")
        assert gm.lines["scene_items"]["sold_out"] in reply["narration"]
        after = gm._read("bay")
        assert after["npcs"]["Ada"]["wallet"] == 16 and not after["bag"].get("Atlas")
        assert after["heroes"]["Kai"]["bag"]["Atlas"] == 1


def test_same_price_same_item_must_have_one_known_seller(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        store(gm)
        records(gm, "shop: Store | 24/7\ngoods: Store | Atlas | 4")
        before = view(gm)["coins"]
        records(gm, "Purchase Iris: Atlas | 7")
        assert view(gm)["coins"] == before
        act(gm, "shop Market")
        records(gm, "Purchase Iris: Atlas | 7")
        assert view(gm)["coins"] == before - 4
        assert shelf(gm) == []
        act(gm, "shop Store")
        assert shelf(gm) == [{"item": "Atlas", "price": "4"}]


def test_unscheduled_goods_and_manual_resupply(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        store(gm)
        act(gm, "shop Market")
        records(gm, "Purchase Iris: Tin | 7 | Market")
        assert shelf(gm) == [{"item": "Atlas", "price": "4"}]
        records(gm, "goods: Market | Tin | 5")
        act(gm, "wait 24")
        assert shelf(gm)[-1] == {"item": "Tin", "price": "5"}
        records(gm, "Purchase Kai: Atlas | 4 | Market | prepaid")
        assert shelf(gm) == [{"item": "Tin", "price": "5"}]
        assert gm._read("bay")["heroes"]["Kai"]["coins"] == 0


@pytest.mark.parametrize(
    "standing,base,price",
    [
        (40, 100, 90),
        (39, 100, 100),
        (-39, 100, 100),
        (-40, 100, 115),
        (-40, 10, 12),
        (-40, 30, 34),
        (40, 1, 1),
    ],
)
def test_rates_on_card_and_at_checkout(tmp_path, standing, base, price):
    with opened(tmp_path) as gm:
        start(gm)
        store(gm, price=base)
        gm.gm_resources("bay", "Kai", money=200)
        act(gm, f"standing town|{standing}")
        act(gm, "shop Market", "Kai")
        assert shelf(gm, "Kai") == [{"item": "Atlas", "price": str(price)}]
        assert act(gm, "purchase Atlas", "Kai")["coins"] == 200 - price
        assert gm._read("bay")["stores"]["Market"]["prices"]["Atlas"] == base


def test_rates_apply_once_to_receipts_and_new_stock(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        store(gm, price=100)
        gm.gm_resources("bay", "Kai", money=200)
        act(gm, "standing town|40")
        act(gm, "shop Market")
        gm.gm_mode("bay", "narrated")
        scene(gm, "You bought the Atlas for 77.")
        assert view(gm, "Kai")["coins"] == 110
        act(gm, "wait 24")
        assert shelf(gm) == [{"item": "Atlas", "price": "84"}]


def old_shop(tmp_path, rows, items=(), day=1):
    world = {
        "продано": {"Market": rows, "Remote": [{"товар": "private"}]},
        "репутация": {"город": 99, "Dock": -40},
    }
    src = legacy(tmp_path, [], world=world, day=day)
    with closing(sqlite3.connect(src)) as db, db:
        db.execute("CREATE TABLE gm_shops(party_key,name,place,hours)")
        db.execute("INSERT INTO gm_shops VALUES ('p','Market','Dock','24/7')")
        db.execute("CREATE TABLE gm_goods(party_key,shop,item,price)")
        db.executemany(
            "INSERT INTO gm_goods VALUES ('p','Market',?,100)", [(x,) for x in items]
        )
    return src


def test_history_respects_place_standing_and_live_listings(tmp_path):
    row = {"товар": "Atlas", "цена": 100, "день": 1, "unused": "private"}
    src = old_shop(
        tmp_path,
        [row, dict(row, товар="map"), dict(row, товар="Pass", пополнено=1)],
        ["Map"],
    )
    dest = tmp_path / "game.db"
    preview = transfer(src, dest, "p", "bay", with_rumors=True)
    assert not dest.exists() and "Atlas" not in str(preview)
    assert transfer(src, dest, "p", "bay", with_rumors=True, apply=True) == preview | {
        "applied": True
    }
    with opened(tmp_path) as gm:
        act(gm, "shop Market")
        assert shelf(gm) == [{"item": "Map", "price": "115"}]
        assert "private" not in str(gm._read("bay"))
        act(gm, "wait 24")
        assert shelf(gm) == [
            {"item": "Map", "price": "115"},
            {"item": "Atlas", "price": "108"},
        ]


def test_history_survives_full_shop_then_expires(tmp_path):
    row = {"товар": "Atlas", "цена": 100, "день": 1}
    src = old_shop(tmp_path, [row], ["Map", "Tin", "Pass", "Tea"], day=14)
    transfer(src, tmp_path / "game.db", "p", "bay", apply=True)
    with opened(tmp_path) as gm:
        act(gm, "shop Market")
        act(gm, "wait 24")
        assert len(shelf(gm)) == 4
        assert gm._read("bay")["stores"]["Market"]["sold"] == {"Atlas": 1}
        act(gm, "wait 24")
        assert "Atlas" not in str(gm._read("bay")["stores"])


@pytest.mark.parametrize(
    "bad", [{"цена": True}, {"день": 2}, {"товар": ""}, {"пополнено": -1}]
)
def test_history_rejects_invalid_rows_without_writes(tmp_path, bad):
    src = old_shop(tmp_path, [{"товар": "Atlas", "цена": 100, "день": 1} | bad])
    dest = tmp_path / "game.db"
    with pytest.raises(ValueError):
        transfer(src, dest, "p", "bay", apply=True)
    assert not dest.exists()
