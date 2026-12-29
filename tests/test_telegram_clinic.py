"""Treatment from translated Telegram menus, including a shared table and stale quotes."""

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from test_forum_party import draft, open_table, select, start, world
from test_game_panels import enter
from test_game_panels import panel as panel
from test_telegram_topics import bot as bot

from ely.core.scope import reset_scope, set_scope


def offer(ui, price):
    return next(text for text in ui.buttons() if f" · {price}" in text)


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_telegram_clinic_quote_cancel_and_recovery(panel, lang):
    with panel(lang) as ui:
        ui.gm.gm_create("bay", "Quay", "Find a pilot", "Iris")
        enter(ui)
        clinic = ui.gm.lines["panel"]["clinic"]
        assert clinic not in ui.buttons()
        ui.gm.gm_act("bay", "injury wrist|1", 0)
        enter(ui)
        before = ui.state()
        assert clinic in ui.buttons()
        assert "Iris" in ui.tap(clinic)
        assert ui.gm.lines["panel"]["due"] in ui.tap(offer(ui, 550))
        ui.tap(ui.t["btn_back"])
        assert ui.state() == before
        ui.tap(offer(ui, 150))
        confirm = ui.buttons()[ui.t["btn_clinic_confirm"]]
        assert ui.t["stale"] in ui.tap(callback=confirm, user="73")
        assert ui.state() == before
        ui.tap(callback=confirm)
        after = ui.state()
        assert after["hp"] == after["max_hp"] and not after.get("ward")
        assert after["debt"] == 138 and clinic not in ui.buttons()
        assert ui.t["stale"] in ui.tap(callback=confirm)
        assert ui.state() == after


def injured_group(c):
    start(c)
    c.send(button=draft(c, 73, "Mira"), user=73)
    scope, key = c.app.store.db.execute(
        "SELECT scope,campaign FROM gm_campaign"
    ).fetchone()
    tok = set_scope(scope)
    try:
        gm = c.app.registry.plugins["gm"].instance
        result = json.loads(
            gm._resolve_turn(key, "injury wrist|1", world(c)["turn"], hero="Mira")
        )
        assert result["heroes"]["Mira"]["wounds"]
    finally:
        reset_scope(tok)
    return gm, scope, key


def test_forum_treatment_is_bound_to_patient_player_and_revision(bot):
    with bot() as c:
        gm, _, _ = injured_group(c)
        clinic = gm.lines["panel"]["clinic"]
        select(c, 73, "Mira")
        c.tap(c.t["btn_sit"], user=73)
        c.tap(clinic, user=73)
        c.tap(offer(c, 550), user=73)
        old = c.buttons()[c.t["btn_clinic_confirm"]]
        before = world(c)
        assert c.t["stale"] in c.send(button=old, user=72)
        select(c, 73, "Kai")
        assert c.t["stale"] in c.send(button=old, user=73)
        assert world(c) == before
        select(c, 73, "Mira")
        c.tap(clinic, user=73)
        c.tap(offer(c, 550), user=73)
        c.tap(c.t["btn_clinic_confirm"], user=73)
        admitted = world(c)
        patient = admitted["heroes"]["Mira"]
        assert patient["ward"]["fee"] == 550
        assert patient["debt"] == 550 - before["heroes"]["Mira"]["coins"]
        assert admitted["coins"] == before["coins"] and not admitted.get("debt")
        assert c.t["stale"] in c.send(button=old, user=73)
        assert world(c) == admitted
    with bot() as c:
        select(c, 72, "Kai")
        assert clinic not in c.buttons()
        c.send("wait 23 hours", user=72)
        open_table(c, 73)
        details = c.tap(clinic, user=73)
        assert "Mira" in details and "01:00" in details
        assert not any("550" in text for text in c.buttons())
        release = c.buttons()[gm.lines["panel"]["until_discharge"]]
        assert c.t["stale"] in c.send(button=release, user=72)
        c.send("wait 1 hour", user=72)
        after = world(c)
        assert "ward" not in after["heroes"]["Mira"]
        assert after["history"][-1]["actor"] == "Kai"
        assert (
            "Mira" in after["last"] and after["last"].count(gm.lines["discharge"]) == 1
        )
        assert c.t["stale"] in c.send(button=release, user=73)
        assert world(c) == after


def test_simultaneous_forum_actions_commit_once(bot):
    with bot() as c:
        gm, scope, key = injured_group(c)
        before = world(c)
        gate = Barrier(2)

        def run(hero, action):
            token = set_scope(scope)
            try:
                gate.wait(timeout=10)
                return json.loads(
                    gm._resolve_turn(key, action, before["turn"], hero=hero)
                )
            finally:
                reset_scope(token)

        with ThreadPoolExecutor(max_workers=2) as workers:
            one = workers.submit(run, "Mira", "admit 1")
            two = workers.submit(run, "Kai", "wait 15m")
            results = [f.result(timeout=20) for f in (one, two)]
        assert sorted(r.get("error", "") for r in results) == ["", "stale"]
        saved = world(c)
        assert saved["turn"] == before["turn"] + 1
        assert len(saved["history"]) == len(before["history"]) + 1
        assert bool(saved["heroes"]["Mira"].get("ward")) == ("error" not in results[0])


@pytest.mark.parametrize("leave", ["back", "switch"])
def test_private_quote_is_invalid_after_cancel_or_hero_switch(panel, leave):
    with panel("en") as ui:
        ui.gm.gm_create("bay", "Quay", "Find a pilot", "Iris")
        ui.gm.gm_hero("bay", "second", "Finn")
        ui.gm.gm_act("bay", "injury wrist|1", ui.state()["revision"])
        before = ui.state()
        enter(ui)
        roster = ui.buttons()[ui.t["btn_roster"]]
        ui.tap(ui.gm.lines["panel"]["clinic"])
        ui.tap(offer(ui, 550))
        confirm = ui.buttons()[ui.t["btn_clinic_confirm"]]
        if leave == "back":
            ui.tap(ui.t["btn_back"])
        else:
            ui.tap(callback=roster)
            ui.tap(next(k for k in ui.buttons() if k.startswith("Finn · ")))
        assert ui.t["stale"] in ui.tap(callback=confirm)
        assert ui.state() == before


def test_miniapp_same_key_separate_users_and_wait_to_exact_discharge(
    tmp_path, monkeypatch
):
    from contextlib import closing

    from test_workstation_port import prepare

    from ely.app import App

    cfg = prepare(tmp_path, monkeypatch, "gm local_web telegram miniapp")
    one, two = ({"user": {"id": uid}} for uid in (72, 73))
    with closing(App(cfg)) as app:
        web = app.registry.channels["local_web"]
        for auth, name in ((one, "Iris"), (two, "Finn")):
            web.telegram_g_start(auth, {"party": "bay", "world": "Port", "hero": name})
        untouched = web.telegram_game(two, "bay")

        def act(action, **changes):
            revision = web.telegram_game(one, "bay")["revision"]
            return web.telegram_game_action(
                one,
                {"party": "bay", "action": action, "revision": revision, "hero": "Iris"}
                | changes,
            )

        act("injury wrist|1")
        offer = web.telegram_game(one, "bay")["clinic"]["hosp"][1]
        act("clinic", what=offer["key"], price=0)
        stay = web.telegram_game(one, "bay")
        assert stay["ward"]["fee"] == offer["price"] == 950
        assert stay["clinic"]["wait"]["minutes"] == 1440
        assert "48:00" in stay["clinic"]["remaining"]
        act("wait", minutes=1440)
        act("wait", minutes=1439)
        final = web.telegram_game(one, "bay")
        assert final["clinic"]["wait"]["minutes"] == 1
        assert "00:01" in final["clinic"]["remaining"]
        act("wait", minutes=1)
        recovered = web.telegram_game(one, "bay")
        assert not recovered["clinic"]["status"] and "wait" not in recovered["clinic"]
        assert recovered["simulation"]["minutes"] == stay["ward"]["until"]
        assert recovered["simulation"]["debt"] == offer["debt"]
        assert web.telegram_game(two, "bay") == untouched
