"""A party handoff requires the sender's current menu and explicit approval."""

import json
from contextlib import closing

import pytest
from test_game_panels import enter
from test_game_panels import panel as panel
from test_workstation_port import prepare

from ely.app import App
from ely.core.scope import reset_scope, set_scope


def prepare_pack(gm):
    gm.gm_create("bay", "Pier", "Find a pilot", "Iris")
    gm.panel_action("bay", 0, "hero_add", {"name": "Kai"})
    gm.gm_item("bay", "Pass", "Iris")


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_review_and_cancel_transfer(panel, lang):
    with panel(lang) as ui:
        prepare_pack(ui.gm)
        before = ui.state()
        book = before["handoff"]

        def review():
            enter(ui)
            ui.tap(ui.t["btn_inventory"])
            ui.tap("Pass × 1")
            ui.tap(book["title"])
            check = ui.tap("Kai")
            assert all(x in check for x in ("Iris", "Kai", "Pass"))
            return ui.buttons()[book["confirm"]]

        cancelled = review()
        ui.tap(ui.t["sheet_cancel"])
        assert ui.t["stale"] in ui.tap(callback=cancelled)
        assert before == ui.state()
        callback = review()
        assert ui.t["stale"] in ui.tap(callback=callback, user="73")
        assert "Pass" in ui.tap(callback=callback)
        assert ui.t["stale"] in ui.tap(callback=callback)
        assert not ui.state()["bag"].get("Pass")
        assert json.loads(ui.gm.actor_state("bay", "Kai"))["bag"]["Pass"] == 1


def test_miniapp_requires_correct_sender_and_turn(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web telegram miniapp")
    user = {"user": {"id": 72}}
    with closing(App(cfg)) as app:
        web = app.registry.channels["local_web"]
        gm = app.registry.plugins["gm"].instance
        scope = set_scope("telegram:72")
        try:
            prepare_pack(gm)
        finally:
            reset_scope(scope)
        state = web.telegram_game(user, "bay")
        data = {
            "party": "bay",
            "action": "handoff_move",
            "hero": "Iris",
            "revision": state["revision"],
            "target": state["handoff"]["recipients"][0]["token"],
            "item": "Pass",
        }
        for bad in [
            {"hero": ""},
            {"hero": "Kai"},
            {"revision": None},
            {"item": []},
            {"target": "Kai"},
        ]:
            with pytest.raises(ValueError):
                web.telegram_game_action(user, data | bad)
        web.telegram_game_action(user, data)
        with pytest.raises(ValueError):
            web.telegram_game_action(user, data)
        assert not any(
            item["name"] == "Pass"
            for item in web.telegram_game(user, "bay")["hero"]["items"]
        )


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_solo_handoff_to_contact(panel, lang):
    with panel(lang) as ui:
        ui.gm.gm_create("bay", "Pier", "Find a pilot", "Iris")
        ui.gm.gm_npc("bay", "Ada", card="inventory: Map")
        ui.gm.gm_item("bay", "Pass", "Iris")
        before = ui.state()
        book = before["handoff"]
        enter(ui)
        ui.tap(ui.t["btn_inventory"])
        ui.tap("Pass × 1")
        ui.tap(book["title"])
        check = ui.tap("Ada")
        assert all(x in check for x in ("Iris", "Ada", "Pass"))
        assert ui.state() == before
        callback = ui.buttons()[book["confirm"]]
        assert "Pass" in ui.tap(callback=callback)
        assert ui.t["stale"] in ui.tap(callback=callback)
        assert not ui.state()["bag"].get("Pass")
        assert json.loads(ui.gm.gm_npcs("bay"))["Ada"]["inventory"] == ["Map", "Pass"]


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_quick_sale_is_quoted_for_one_turn(panel, lang):
    with panel(lang) as ui:
        prepare_pack(ui.gm)
        ui.gm.panel_action(
            "bay",
            ui.state()["revision"],
            "records",
            {"text": "Appraisal Iris: Pass | 9"},
        )
        before = ui.state()
        enter(ui)
        ui.tap(ui.t["btn_inventory"])
        ui.tap("Pass × 1")
        label = ui.gm.item_info(before, "Pass")["sell_label"]
        assert "9" in label
        callback = ui.buttons()[label]
        assert ui.t["stale"] in ui.tap(callback=callback, user="73")
        assert "+9" in ui.tap(callback=callback)
        assert ui.t["stale"] in ui.tap(callback=callback)
        assert ui.state()["coins"] == before["coins"] + 9 and not ui.state()["bag"].get(
            "Pass"
        )


def test_miniapp_sale_bound_to_hero_item_and_revision(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web telegram miniapp")
    user = {"user": {"id": 72}}
    with closing(App(cfg)) as app:
        web = app.registry.channels["local_web"]
        gm = app.registry.plugins["gm"].instance
        scope = set_scope("telegram:72")
        try:
            prepare_pack(gm)
            gm.panel_action(
                "bay",
                gm._read("bay")["turn"],
                "records",
                {"text": "Appraisal Iris: Pass | 9"},
            )
        finally:
            reset_scope(scope)
        state = web.telegram_game(user, "bay")
        data = {
            "party": "bay",
            "hero": "Iris",
            "revision": state["revision"],
            "action": "sell_item",
            "item": "Pass",
            "price": 123,
        }
        assert any("9" in i.get("sell_label", "") for i in state["hero"]["items"])
        for patch in (
            {"hero": ""},
            {"hero": "Kai"},
            {"revision": None},
            {"action": "sell Pass"},
            {"item": "Pass | 12"},
            {"item": []},
        ):
            with pytest.raises(ValueError):
                web.telegram_game_action(user, data | patch)
        web.telegram_game_action(user, data)
        with pytest.raises(ValueError):
            web.telegram_game_action(user, data)
        assert web.telegram_game(user, "bay")["coins"] == state["coins"] + 9


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_shop_confirmation_for_one_member_and_one_sale(panel, lang):
    with panel(lang) as ui:
        prepare_pack(ui.gm)
        ui.gm.panel_action(
            "bay",
            ui.state()["revision"],
            "records",
            {"text": "shop: Market | 24/7\ngoods: Market | Atlas | 4"},
        )
        enter(ui)
        ui.tap(ui.t["btn_inventory"])
        ui.tap(ui.gm.lines["move_shop"])
        ui.tap("Market")
        before = ui.state()
        lines = ui.gm.lines["scene_items"]
        confirm = ui.tap("Atlas · 4")
        assert all(x in confirm for x in ("Iris", "Atlas", "Market", "4"))
        rejected = ui.buttons()[lines["buy"]]
        ui.tap(ui.t["sheet_cancel"])
        assert ui.t["stale"] in ui.tap(callback=rejected)
        assert ui.state() == before
        enter(ui)
        ui.tap(ui.t["btn_inventory"])
        ui.tap(ui.gm.lines["move_shop"])
        ui.tap("Market")
        ui.tap("Atlas · 4")
        done = ui.buttons()[lines["buy"]]
        assert ui.t["stale"] in ui.tap(callback=done, user="73")
        assert lines["empty"] in ui.tap(callback=done)
        assert ui.t["stale"] in ui.tap(callback=done)
        assert ui.state()["coins"] == before["coins"] - 4
        assert ui.state()["bag"]["Atlas"] == 1
        assert not ui.gm._read("bay")["heroes"]["Kai"]["bag"].get("Atlas")


def test_shop_solo_default_and_expired_price(panel):
    with panel() as ui:
        ui.gm.gm_create("bay", "Pier", "Find a boat", "Iris")
        enter(ui)
        ui.tap(ui.t["btn_inventory"])
        ui.tap(ui.gm.lines["move_shop"])
        ui.tap(ui.gm.lines["panel"]["goods"]["bandage"] + " · 5")
        callback = ui.buttons()[ui.gm.lines["scene_items"]["buy"]]
        ui.gm.gm_act("bay", "standing town|40", ui.state()["revision"])
        assert ui.t["stale"] in ui.tap(callback=callback)
        assert ui.state()["coins"] == 12
