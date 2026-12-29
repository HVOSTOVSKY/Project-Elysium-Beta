"""Use the installed inventory, callback store and app transport for crafting."""

from contextlib import closing

import pytest
from test_forum_party import draft, select, start, world
from test_game_panels import enter
from test_game_panels import panel as panel
from test_telegram_topics import bot as bot
from test_workstation_port import prepare

from ely.app import App
from ely.core.scope import reset_scope, set_scope


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_workshop_button_and_stale_recipe(panel, lang):
    with panel(lang) as ui:
        ui.gm.gm_create("bay", "Quay", "Find a pilot", "Iris")
        enter(ui)
        ui.tap(ui.t["btn_inventory"])
        labels = ui.gm.lines["panel"]["workshop"]
        goods = ui.gm.lines["panel"]["goods"]
        ui.tap(labels["title"])
        ui.tap(labels["add"])
        prefix = ui.gm.db.execute(
            "SELECT prefix FROM channel_prompts ORDER BY rowid DESC LIMIT 1"
        ).fetchone()[0]
        ui.tap(reply=prefix + f" Kit|2×{goods['ration']};{goods['bandage']}|35")
        assert ui.state()["recipes"]["Kit"]["inputs"] == {"ration": 2, "bandage": 1}
        ui.tap(ui.t["btn_inventory"])
        report = ui.tap(labels["title"])
        assert "3/2" in report and goods["ration"] in report
        make = next(value for label, value in ui.buttons().items() if "Kit" in label)
        assert ui.t["stale"] in ui.tap(callback=make, user="73")
        before = ui.state()
        ui.tap(callback=make)
        after = ui.state()
        assert after["bag"] == {"ration": 1, "bandage": 1, "Kit": 1}
        assert after["simulation"]["minutes"] - before["simulation"]["minutes"] == 35
        assert ui.t["stale"] in ui.tap(callback=make)
        assert ui.state() == after
    with panel(lang) as ui:
        enter(ui)
        ui.tap(ui.t["btn_inventory"])
        assert "1/2" in ui.tap(labels["title"])
        assert not any("Kit" in label for label in ui.buttons())


def test_mobile_recipe_and_craft_verify_stock_on_server(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web telegram miniapp")
    user = {"user": {"id": 72}}
    with closing(App(cfg)) as app:
        web = app.registry.channels["local_web"]
        web.telegram_g_start(user, {"party": "bay", "world": "Port", "hero": "Iris"})

        def play(action, revision, **changes):
            return web.telegram_game_action(
                user, {"party": "bay", "hero": "Iris", "action": action, "revision": revision} | changes
            )

        before = web.telegram_game(user, "bay")
        play("workshop_add", before["revision"], recipe="Kit|2×ration;bandage|45")
        ready = web.telegram_game(user, "bay")
        assert ready["workshop"]["recipes"][0]["ready"]
        assert ready["time"] == before["time"]
        for payload in ({"hero": ""}, {"revision": None}, {"revision": before["revision"]}):
            with pytest.raises(ValueError):
                web.telegram_game_action(user, {
                    "party": "bay", "action": "workshop_make", "item": "Kit",
                    "revision": ready["revision"], "hero": "Iris",
                } | payload)
        assert web.telegram_game(user, "bay") == ready
        play("workshop_make", ready["revision"], item="Kit", minutes=0, inputs={})
        current = web.telegram_game(user, "bay")
        assert current["bag"] == {"Kit": 1, "ration": 1, "bandage": 1}
        assert current["simulation"]["minutes"] - before["simulation"]["minutes"] == 45
        assert not current["workshop"]["recipes"][0]["ready"]
        with pytest.raises(ValueError):
            play("workshop_make", current["revision"], item="Kit", ready=True)
        assert web.telegram_game(user, "bay") == current


def test_shared_workshop_uses_only_the_selected_backpack(bot):
    with bot() as c:
        start(c)
        c.send(button=draft(c, 73, "Mira"), user=73)
        scope, key = c.app.store.db.execute("SELECT scope,campaign FROM gm_campaign").fetchone()
        token = set_scope(scope)
        try:
            gm = c.app.registry.plugins["gm"].instance
            gm.gm_item(key, "Silk", "Mira")
            gm.panel_action(key, world(c)["turn"], "records", {"text": "recipe: Bow|Silk|12"})
            labels = gm.lines["panel"]["workshop"]
        finally:
            reset_scope(token)

        def open_book():
            c.tap(c.t["btn_inventory"], user=73)
            return c.tap(labels["title"], user=73)

        select(c, 73, "Mira")
        c.tap(c.t["btn_sit"], user=73)
        assert "1/1" in open_book()
        make = next(v for k, v in c.buttons().items() if "Bow" in k)
        before = world(c)
        assert c.t["stale"] in c.send(button=make, user=72)
        select(c, 73, "Kai")
        assert "0/1" in open_book()
        assert c.t["stale"] in c.send(button=make, user=73)
        assert world(c) == before
        select(c, 73, "Mira")
        open_book()
        c.tap(next(k for k in c.buttons() if "Bow" in k), user=73)
        after = world(c)
        assert after["bag"] == before["bag"]
        assert after["heroes"]["Mira"]["bag"]["Bow"] == 1
        assert after["heroes"]["Mira"]["bag"]["Silk"] == 0
