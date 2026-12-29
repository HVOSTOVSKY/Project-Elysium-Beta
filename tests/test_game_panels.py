"""Operate the game through real Telegram callback payloads in an installed profile."""

import json
from contextlib import closing, contextmanager
from types import SimpleNamespace

import pytest
from test_workstation_port import prepare

from ely.app import App
from ely.channels import Transport
from ely.conversation import Conversations
from ely.core.scope import reset_scope, set_scope
from ely.i18n import pack


@pytest.fixture
def panel(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "telegram gm")
    sent = []

    def api(method, url, headers, data):
        if url.endswith("sendRichMessage"):
            raise OSError("HTTP 400")
        assert url.endswith("sendMessage")
        sent.append(data)
        return {"ok": True, "result": {"message_id": len(sent)}}

    def buttons():
        return {
            b["text"]: b["callback_data"]
            for row in sent[-1]["reply_markup"]["inline_keyboard"]
            for b in row
        }

    def tap(label="", *, callback="", user="72", reply=""):
        value = callback or (buttons()[label] if label else None)
        channel.deliver(len(sent) + 1, user, user, reply or "/game", callback=value)
        assert "/gm" not in sent[-1]["text"]
        return sent[-1]["text"]

    @contextmanager
    def open_panel(lang="en"):
        nonlocal channel
        cfg.locale = lang
        with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
            channel = Transport(chat, "telegram", {"users": [72, 73]}, "fixture", api)
            gm = app.registry.plugins["gm"].instance
            token = set_scope("telegram:72")
            try:
                yield SimpleNamespace(
                    gm=gm,
                    tap=tap,
                    buttons=buttons,
                    t=pack(lang)["game"],
                    state=lambda: json.loads(gm.gm_state("bay")),
                )
            finally:
                reset_scope(token)

    channel = None
    return open_panel


def enter(ui):
    ui.tap()
    return ui.tap(next(name for name in ui.buttons() if "Iris" in name))


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_wait_on_screen(panel, lang):
    with panel(lang) as ui:
        ui.gm.gm_create("bay", "Quay", "Find a pilot", "Iris")
        ui.gm.gm_act("bay", "event today 07:20|Ferry", 0)
        enter(ui)
        t = ui.t
        assert "Ferry" in ui.tap(t["btn_clock"])
        short = ui.buttons()[t["clock_short"]]
        assert t["stale"] in ui.tap(callback=short, user="73")
        assert "06:15" in ui.tap(callback=short)
        assert "07:20" in ui.tap(t["clock_event"])
        assert t["clock_event"] not in ui.buttons()
        assert "19:00" in ui.tap(t["clock_evening"])
        ui.tap("08:00")
        assert ui.state()["alarm"] == "08:00"
        sleep = ui.buttons()[t["clock_wake"].format(time="08:00")]
    with panel(lang) as ui:
        assert "08:00" in ui.tap(callback=sleep)
        assert ui.state()["simulation"]["minutes"] == 1920
        assert t["stale"] in ui.tap(callback=short)
        assert ui.state()["simulation"]["minutes"] == 1920


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_wardrobe_and_bag(panel, lang):
    with panel(lang) as ui:
        g = ui.gm
        g.gm_create("bay", "Quay", "Find a pilot", "Iris")
        g.gm_item("bay", "Coat", "Iris", slot="body", about="Warm")
        g.gm_item("bay", "Jacket", "Iris", slot="body")
        g.gm_item("bay", "Potion", "Iris", about="Mint")
        enter(ui)
        t = ui.t
        page = ui.tap(t["btn_wardrobe"])
        assert "Jacket" in page and "Coat" in page
        ui.tap(next(x for x in ui.buttons() if "Coat" in x))
        wear = ui.buttons()[t["wear_on"]]
        assert t["stale"] in ui.tap(callback=wear, user="73")
        ui.tap(callback=wear)
        assert ui.state()["gear"]["body"] == "Coat"
        assert ui.state()["bag"]["Jacket"] == 1
        assert t["stale"] in ui.tap(callback=wear)
        enter(ui)
        ui.tap(t["btn_wardrobe"])
        ui.tap(next(x for x in ui.buttons() if "Coat" in x))
        ui.tap(t["wear_off"])
        assert ui.state()["gear"] == {}
        ui.tap(t["btn_inventory"])
        assert "Mint" in ui.tap(next(x for x in ui.buttons() if "Potion" in x))
        ui.tap(t["bag_use"])
        assert not ui.state()["bag"].get("Potion")


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_habit_menu(panel, lang):
    with panel(lang) as ui:
        ui.gm.gm_create("bay", "Port", "Ferry", "Iris")
        enter(ui)
        t = ui.t
        ui.tap(t["btn_clock"])
        ui.tap(t["btn_habits"])
        ui.tap(t["habit_templates"])
        ui.tap(t["habit_all"])
        habits = ui.state()["habits"]
        assert len(habits) >= 3 and all(h["on"] for h in habits)
        pick = next(k for k in ui.buttons() if habits[1]["what"] in k)
        ui.tap(pick)
        old = ui.buttons()[t["habit_disable"]]
        ui.tap(callback=old)
        assert not ui.state()["habits"][1]["on"]
        assert ui.state()["habits"][0]["on"]
        assert t["stale"] in ui.tap(callback=old)
        enter(ui)
        ui.tap(t["btn_clock"])
        ui.tap(t["btn_habits"])
        ui.tap(t["habit_add"])
        ui.tap(t["habit_times"][1])
        prefix = ui.gm.db.execute(
            "SELECT prefix FROM channel_prompts ORDER BY rowid DESC LIMIT 1"
        ).fetchone()[0]
        assert prefix.startswith("/gm compose ")
        ui.tap(reply=prefix + " Close the blinds")
        assert ui.state()["habits"][-1]["what"] == "Close the blinds"
        ui.tap(t["btn_clock"])
        assert "Close the blinds" in ui.tap(t["clock_sleep"])


def test_equipment_lock_and_second_page(panel):
    with panel("en") as ui:
        g, t = ui.gm, ui.t
        g.gm_create("bay", "Quay", "Find a pilot", "Iris")
        g.gm_item("bay", "Amulet", "Iris", slot="neck", cursed=True)
        for i in range(10):
            g.gm_item("bay", f"Kit {i}", "Iris", about="Travel kit")
        enter(ui)
        ui.tap(t["btn_wardrobe"])
        text = ui.tap(next(k for k in ui.buttons() if "Amulet" in k))
        assert t["wear_lock"] in text and t["wear_off"] not in ui.buttons()
        ui.tap(t["btn_wardrobe"])
        ui.tap(t["btn_inventory"])
        ui.tap(t["btn_more"])
        assert t["btn_back"] in ui.buttons()
        ui.tap(next(k for k in ui.buttons() if "Kit" in k))
        ui.tap(t["bag_use"])
        assert t["btn_back"] in ui.buttons()
        assert ui.state()["gear"]["neck"] == "Amulet"


def test_remove_last_habit_and_reject_old_reply(panel):
    with panel("en") as ui:
        g, t = ui.gm, ui.t
        g.gm_create("bay", "Quay", "Find a pilot", "Iris")
        enter(ui)
        ui.tap(t["btn_clock"])
        ui.tap(t["btn_habits"])
        ui.tap(t["habit_add"])
        ui.tap(t["habit_times"][0])
        prefix = g.db.execute(
            "SELECT prefix FROM channel_prompts ORDER BY rowid DESC LIMIT 1"
        ).fetchone()[0]
        ui.tap(reply=prefix + " Open the window")
        ui.tap(next(k for k in ui.buttons() if "Open the window" in k))
        assert t["habit_empty"] in ui.tap(t["habit_delete"])
        assert t["stale"] in ui.tap(reply=prefix + " Open the window")
        assert not ui.state().get("habits")


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
@pytest.mark.parametrize("action", ["btn_map", "btn_people", "btn_routine"])
def test_world_panels_show_game_content_without_cli_hints(panel, lang, action):
    with panel(lang) as ui:
        g = ui.gm
        g.gm_create("bay", "Quay", "Find a pilot", "Iris")
        for i, move in enumerate(
            (
                "meet Kit|Buy tea",
                "travel Station",
                "schedule Kit|06:00=Quay;10:00=Station",
            )
        ):
            assert "error" not in json.loads(g.gm_act("bay", move, i))
        enter(ui)
        text = ui.tap(ui.t[action])
        assert ("Station" if action == "btn_map" else "Kit") in text
        assert ui.t["btn_refresh"] in ui.buttons()


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_outfit_buttons_and_reply_restore_saved_set(panel, lang):
    with panel(lang) as ui:
        gm = ui.gm
        gm.gm_create("bay", "Home", "Ferry", "Iris")
        gm.gm_item("bay", "Coat", "Iris", slot="body")
        gm.gm_item("bay", "Jacket", "Iris", slot="body")
        enter(ui)
        t, w = ui.t, gm.lines["wardrobe"]
        ui.tap(t["btn_wardrobe"])
        ui.tap(w["title"])
        ui.tap(w["save"])
        prefix = gm.db.execute(
            "SELECT prefix FROM channel_prompts ORDER BY rowid DESC LIMIT 1"
        ).fetchone()[0]
        assert "Dawn" in ui.tap(reply=prefix + " Dawn")
        ui.tap(t["btn_wardrobe"])
        ui.tap(next(x for x in ui.buttons() if "Coat" in x))
        ui.tap(t["wear_on"])
        assert ui.state()["gear"]["body"] == "Coat"
        ui.tap(w["title"])
        ui.tap(next(x for x in ui.buttons() if "Dawn" in x))
        button = ui.buttons()[w["wear"]]
        assert t["stale"] in ui.tap(callback=button, user="73")
    with panel(lang) as ui:
        assert "Dawn" in ui.tap(callback=button)
        assert ui.state()["gear"]["body"] == "Jacket"
        assert t["stale"] in ui.tap(callback=button)
        assert t["stale"] in ui.tap(reply=prefix + " Late")
        assert list(ui.state()["outfits"]) == ["Dawn"]


def test_pack_from_grouped_wardrobe_and_wear_away(panel):
    with panel("en") as ui:
        gm = ui.gm
        gm.gm_create("bay", "Home", "Ferry", "Iris")
        for i in range(10):
            gm.panel_action("bay", i, "edit", {"op": "stash", "name": f"Shirt {i}"})
        t, w = ui.t, gm.lines["wardrobe"]
        enter(ui)
        ui.tap(t["btn_wardrobe"])
        ui.tap(w["all"])
        ui.tap(t["btn_more"])
        ui.tap(next(x for x in ui.buttons() if "Shirt 9" in x))
        ui.tap(w["pack"])
        gm.gm_act("bay", "travel Pier", ui.state()["revision"])
        enter(ui)
        assert w["away"] in ui.tap(t["btn_wardrobe"])
        ui.tap(next(x for x in ui.buttons() if "Shirt 9" in x))
        assert w["store"] not in ui.buttons()
        ui.tap(t["wear_on"])
        assert "Shirt 9" in ui.state()["gear"].values()


def test_shelf_price_and_clinic_debt_are_scoped_to_the_selected_hero(
    tmp_path, monkeypatch
):
    cfg = prepare(tmp_path, monkeypatch, "local_web gm")
    with closing(App(cfg)) as app:
        web = app.registry.plugins["local_web"].instance
        app.registry.plugins["gm"].instance.gm_create(
            "port", "Port", "Find the key", "Jo"
        )

        def act(action, hero="Jo", **data):
            revision = web.game_state("port", hero)["revision"]
            response = web.game_act(
                dict(data, party="port", action=action, hero=hero, revision=revision)
            )
            assert "error" not in response

        act("hero_add", name="Kai")
        act("edit", "Kai", op="money", value=42)
        act("shop")
        act("injury wrist|1", "Kai")
        shopping = web.game_state("port", "Kai")
        assert shopping["shop_card"]["money"] == "42"
        assert web.game_state("port", "Jo")["shop_card"]["money"] == "12"
        act(
            "shop_buy",
            "Kai",
            shop=shopping["shop_card"]["shop"],
            item="bandage",
            price=0,
        )
        updated = web.game_state("port", "Kai")
        quote = updated["clinic"]["hosp"][0]
        assert updated["coins"] == 37 and quote["debt"] == 513
        act("clinic", "Kai", what=quote["key"], price=0)

    cfg.locale = "ja"
    with closing(App(cfg)) as app:
        web = app.registry.plugins["local_web"].instance
        admitted = web.game_state("port", "Kai")
        other = web.game_state("port", "Jo")
        assert admitted["simulation"]["debt"] == 513
        assert admitted["clinic"]["status"] == "病院"
        assert other["coins"] == 12 and other["simulation"]["debt"] == 0
        assert not other["clinic"]["status"]
        response = web.game_act(
            {"party": "port", "action": "rest 24", "hero": "Kai", "revision": admitted["revision"]}
        )
        assert "error" not in response
        recovered = web.game_state("port", "Kai")
        assert "退院 · 病院" in recovered["last"]
        assert not recovered["clinic"]["status"]


@pytest.mark.parametrize("locale", ["ru", "en", "ja", "zh"])
def test_battle_history_is_readable_after_restart(tmp_path, monkeypatch, locale):
    cfg = prepare(tmp_path, monkeypatch, "local_web gm")
    with closing(App(cfg)) as app:
        gm = app.registry.plugins["gm"].instance
        gm.gm_create("port", "Port", "At the gate", "Jo")
        gm.panel_action("port", 0, "enemy_add", {"name": "Gate guard", "hp": 35})
        gm.panel_action("port", 1, "combat_start", {"order": ["Jo", "Gate guard"]})
        gm.panel_action("port", 2, "turn_pass", {"hero": "Jo"})
        gm.panel_action("port", 3, "combat_stop", {"hero": "Jo"})
        original = gm._read("port")

    cfg.locale = locale
    with closing(App(cfg)) as app:
        web = app.registry.plugins["local_web"].instance
        gm = app.registry.plugins["gm"].instance
        view = web.game_state("port")
        messages = web.game_history("port")["messages"][1:]
        assert [m["role"] for m in messages] == ["gm"] * 4
        lines = [m["text"] for m in messages]
        assert lines == view["log"]
        assert view["chronicle"] == ["At the gate", *lines]
        assert lines[-1] == view["last"]
        assert all("Gate guard" in line for line in lines[:3])
        assert "Jo → Gate guard" in lines[1]
        assert all(line and not any(c in line for c in "{}[]") for line in lines)
        assert web.game_history("port", after=3)["messages"] == messages[-1:]
        assert gm._read("port") == original


@pytest.mark.parametrize("locale", ["ru", "en", "ja", "zh"])
def test_join_is_a_readable_event_in_saved_panel_history(tmp_path, monkeypatch, locale):
    cfg = prepare(tmp_path, monkeypatch, "local_web gm")
    with closing(App(cfg)) as app:
        gm = app.registry.plugins["gm"].instance
        gm.gm_create("port", "Port", "Visit the tower", "Jo")
        gm.panel_action("port", 0, "hero_add", {"name": "Kai", "backstory": "old-sheet-note"})
        raw = gm._read("port")
        assert raw["history"][-1]["action"] == "_join"

    cfg.locale = locale
    with closing(App(cfg)) as app:
        web = app.registry.plugins["local_web"].instance
        gm = app.registry.plugins["gm"].instance
        view = web.game_state("port")
        history = web.game_history("port")
        line = view["last"]
        assert "Kai" in line and "{" not in line and "old-sheet-note" not in line
        assert history["messages"][-1] == {"role": "gm", "text": line}
        assert view["log"][-1] == view["chronicle"][-1] == line
        assert web.game_history("port", after=1)["messages"] == []
        assert gm._read("port") == raw
        web.game_act({"action": "edit", "op": "money", "hero": "Kai", "value": 42, "party": "port", "revision": 1})
        updated = web.game_history("port", after=1)
        assert updated["last_id"] == 2
        assert len(updated["messages"]) == 1
        assert updated["messages"][0]["text"] not in {"panel_change", "money"}


def test_template_paging_and_one_step_undo(panel):
    with panel("en") as ui:
        ui.gm.gm_create("bay", "Port", "Visit tower", "Iris")
        t = ui.t
        enter(ui)
        ui.tap(t["btn_clock"])
        ui.tap(t["btn_habits"])
        ui.tap(t["habit_templates"])
        assert t["btn_more"] in ui.buttons()
        ui.tap(t["btn_more"])
        assert t["btn_back"] in ui.buttons()
        old = ui.buttons()[t["habit_all"]]
        ui.tap(callback=old)
        result = ui.state()
        assert result["revision"] == 1
        assert 20 <= len(result["habits"]) <= 40
        assert all(h["source"] == "base" for h in result["habits"])
        assert len({h["template"] for h in result["habits"]}) == len(result["habits"])
        assert t["stale"] in ui.tap(callback=old)
        ui.gm.rewind("bay", result["revision"])
        assert not ui.state().get("habits")


def test_habit_progress_reset_keeps_other_heroes_and_can_be_undone(panel):
    with panel("en") as ui:
        gm = ui.gm
        gm.gm_create("bay", "Port", "Visit tower", "Iris")
        gm.panel_action("bay", 0, "hero_add", {"name": "Kai"})
        for i, who in enumerate(("Iris", "Kai"), 1):
            gm._resolve_turn("bay", "wait 1", i, hero=who,
                             player_text="Before bed I drink tea.", narrate=False)
        enter(ui)
        ui.tap(ui.t["btn_clock"])
        ui.tap(ui.t["btn_habits"])
        assert "Learning progress" in ui.buttons()
        page = ui.tap("Learning progress")
        assert "Before sleep" in page and "Drink tea" in page and "1/3" in page
        ui.tap("Reset counters")
        old = ui.buttons()["Confirm reset"]
        ui.tap(callback=old)
        assert not ui.state().get("habit_progress")
        assert ui.state()["heroes"]["Kai"]["habit_progress"]
        assert ui.t["stale"] in ui.tap(callback=old)
        gm.rewind("bay", 4)
        assert ui.state()["habit_progress"]


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_private_combat_can_control_every_hero_in_order(panel, lang):
    with panel(lang) as ui:
        ui.gm.gm_create("bay", "Quay", "Find a pilot", "Iris")
        ui.gm.panel_action("bay", 0, "hero_add", {"name": "Kai"})
        enter(ui)
        ui.tap(ui.t["btn_roster"])
        ui.tap(next(label for label in ui.buttons() if label.startswith("Iris · ")))
        ui.gm.panel_action("bay", 1, "enemy_add", {"name": "Guard", "hp": 50, "damage": "d2"})
        ui.gm.panel_action("bay", 2, "combat_start", {"order": ["Iris", "Guard", "Kai"]})
        enter(ui)
        ui.tap(next(label for label in ui.buttons() if label.startswith(ui.t["btn_attack"])))
        assert ui.state()["whose_turn"] == "Guard"
        ui.tap(ui.t["btn_counter"])
        assert ui.state()["whose_turn"] == "Kai"
        ui.tap(ui.t["btn_pass"])
        assert ui.state()["whose_turn"] == "Iris" and ui.state()["round_no"] == 2


@pytest.mark.parametrize("locale", ["ru", "en", "ja", "zh"])
def test_table_events_do_not_impersonate_players_after_restart(tmp_path, monkeypatch, locale):
    cfg = prepare(tmp_path, monkeypatch, "local_web gm")
    with closing(App(cfg)) as app:
        gm = app.registry.plugins["gm"].instance
        gm.gm_create("port", "Port", "At the gate", "Jo")
        gm.gm_place("port", "Tower", about="hidden-door")
        gm.gm_npc("port", "Kai", place="Tower", wants="hidden-plan")
        gm.gm_clock("port", "Flood", 8, 3)
        gm.gm_check("port", "Jo", "mind", why="Read runes", dc=12)
        gm.gm_backstory("port", "Jo", "hidden-story")
        gm.gm_resources("port", "Jo", money=4)
        gm.gm_note("port", "hidden-note")
        gm.panel_action("port", 7, "canon_pin", {"id": 1})
        gm.gm_npc("port", "Mira", notes="hidden-detail" * 32)
        gm.gm_note("port", "another-note")
        original = gm._read("port")
        assert original["turn"] == 10 and "hidden-detail" in original["last"]
        check = json.loads(original["history"][3]["text"])

    cfg.locale = locale
    with closing(App(cfg)) as app:
        web = app.registry.plugins["local_web"].instance
        gm = app.registry.plugins["gm"].instance
        view = web.game_state("port")
        messages = web.game_history("port")["messages"][1:]
        assert [m["role"] for m in messages] == ["gm"] * 8
        lines = [m["text"] for m in messages]
        assert lines == view["log"] == view["chronicle"]
        assert "Tower" in lines[0] and "Kai" in lines[1]
        assert "Flood" in lines[2] and "3/8" in lines[2]
        assert all(w in lines[3] for w in ["Jo", "Read runes", str(check["total"]), "12"])
        assert "Jo" in lines[4] and lines[4] != lines[5]
        assert "canon_pin" not in lines[6]
        assert lines[-1] == view["last"] == view["dialogue"][-1] and "Mira" in lines[-1]
        assert all(line and not any(c in line for c in ("{", "}", "hidden-")) for line in lines)
        assert web.game_history("port", after=8)["messages"] == messages[-1:]
        assert web.game_history("port", after=9)["messages"] == []
        assert gm._read("port") == original


def test_player_can_say_a_tool_name_and_keep_the_real_roll(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web gm")
    with closing(App(cfg)) as app:
        web = app.registry.plugins["local_web"].instance
        gm = app.registry.plugins["gm"].instance
        gm.gm_create("port", "Port", "Gate", "Jo")
        gm._party_roll("port", "d6", "Jo", "Listen", 3)
        gm._resolve_turn("port", "wait 1", 1, player_text="gm_npc", narrate=False)
        gm._resolve_turn("port", "wait 1", 2, player_text="gm_note", narrate=False)
        state = gm._read("port")
        view = web.game_state("port")
        assert "Listen" in view["log"][0] and "d6" in view["log"][0]
        assert [h["action"] for h in view["history"] if not h.get("caption")] == ["gm_npc", "gm_note"]
        assert view["log"][1:] == [h["text"] for h in state["history"][1:]]
        messages = web.game_history("port")["messages"]
        assert [m["text"] for m in messages if m["role"] == "player"] == ["gm_npc", "gm_note"]


def test_attack_reports_damage_and_remaining_health(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web gm")
    cfg.locale = "en"
    with closing(App(cfg)) as app:
        gm = app.registry.plugins["gm"].instance
        web = app.registry.plugins["local_web"].instance
        gm.gm_create("port", "Port", "Gate", "Jo")
        gm.gm_enemy("port", "Guard", 50)
        gm.gm_combat("port", "Jo, Guard")
        hit = json.loads(gm.gm_attack("port", "Jo", "Guard"))["result"]
        expected = f"Attack · Jo → Guard · Damage · {hit['damage']} · Health · {hit['hp']}"
        assert web.game_history("port", after=2)["messages"] == [{"role": "gm", "text": expected}]
        assert web.game_state("port")["chronicle"][-1] == expected


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_private_journal_uses_same_readable_events_as_desktop(panel, lang):
    with panel(lang) as ui:
        ui.gm.gm_create("bay", "Quay", "Find a pilot", "Iris")
        ui.gm.gm_clock("bay", "Flood", 6, 2)
        ui.gm.gm_npc("bay", "Kai", wants="secret-goal")
        ui.gm.gm_note("bay", "secret-note")
        state = ui.state()
        view = ui.gm.panel_view(state, state)
        scene = enter(ui)
        log = ui.tap(ui.t["btn_journal"])
        assert all(line in log for line in view["log"])
        assert "Kai" in log and "Flood" in log and "2/6" in log
        assert all(token not in scene + log for token in ("secret-", "{", "gm_npc", "gm_note"))
        assert ui.state() == state


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_wear_profile_and_laundry_after_reopen(panel, lang):
    with panel(lang) as ui:
        gm = ui.gm
        gm.gm_create("bay", "Quay", "Find a pilot", "Iris")
        gm.gm_item("bay", "Shirt", "Iris", slot="top")
        gm.panel_action("bay", ui.state()["revision"], "edit", {"op": "makeup", "look": "дневной"})
        gm.gm_act("bay", "rest 1", ui.state()["revision"])
        enter(ui)
        labels = gm.lines["panel"]["wear"]
        card = ui.tap(ui.t["btn_profile"])
        assert labels["smudged"] in card and labels["creased"] in card
        enter(ui)
        ui.tap(ui.t["btn_wardrobe"])
        assert labels["creased"] in ui.tap(next(b for b in ui.buttons() if "Shirt" in b))
        wash = ui.buttons()[gm.lines["wardrobe"]["wash"]]
    with panel(lang) as ui:
        ui.tap(callback=wash)
        assert not ui.state()["damage_by_item"].get("Shirt", {}).get("creased")
        assert ui.t["stale"] in ui.tap(callback=wash)


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_diary_panel(panel, lang):
    with panel(lang) as ui:
        ui.gm.gm_create("bay", "Port", "Ferry", "Iris")
        labels = ui.gm.lines["diary"]
        enter(ui)
        assert labels["title"] in ui.buttons()
        ui.tap(labels["title"])
        start = ui.buttons()[labels["start"]]
        assert ui.t["stale"] in ui.tap(callback=start, user="73")
        ui.tap(callback=start)
        ui.tap(labels["write"])
        prefix = ui.gm.db.execute(
            "SELECT prefix FROM channel_prompts ORDER BY rowid DESC LIMIT 1"
        ).fetchone()[0]
        assert "Quay 8" in ui.tap(reply=prefix + " Quay 8")
        assert ui.t["stale"] in ui.tap(callback=start)
    with panel(lang) as ui:
        enter(ui)
        assert "Quay 8" in ui.tap(labels["title"])
        ui.tap(labels["clear"])
        assert ui.state()["diary"]["enabled"]
        ui.tap(labels["confirm"])
        assert not ui.state()["diary"]["enabled"]


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_wardrobe_seasonal_button_rejects_replay(panel, lang):
    with panel(lang) as ui:
        gm = ui.gm
        gm.gm_create("bay", "Street", "Ferry", "Iris")
        gm.gm_item("bay", "Winter coat", "Iris", slot="outer")
        gm.panel_action("bay", ui.state()["revision"], "season_set", {"value": "summer"})
        enter(ui)
        assert "Winter coat" in ui.tap(ui.t["btn_wardrobe"])
        callback = ui.buttons()[gm.lines["seasonal"]["weather_remove"]]
        before = ui.state()
        ui.tap(callback=callback)
        after = ui.state()
        assert after["revision"] == before["revision"] + 1
        assert "Winter coat" not in after["gear"].values()
        assert after["bag"]["Winter coat"] == 1
        ui.tap(callback=callback)
        assert ui.state() == after


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_backpack_inspection_and_single_use_across_restart(panel, lang):
    with panel(lang) as ui:
        g, t = ui.gm, ui.t
        g.gm_create("bay", "Quay", "Find a pilot", "Iris")
        g.gm_damage("bay", "Iris", 5)
        g.gm_thing("bay", "Pass", kind="key", who="Iris", about="Pier gate")
        g.gm_thing("bay", "Mint", kind="consumable", who="Iris", effects="hp: 3")
        enter(ui)
        ui.tap(t["btn_inventory"])
        page = ui.tap(next(x for x in ui.buttons() if "Pass" in x))
        assert t["bag_types"]["ключ"] in page and t["bag_use"] not in ui.buttons()
        ui.tap(t["btn_inventory"])
        page = ui.tap(next(x for x in ui.buttons() if "Mint" in x))
        assert t["bag_types"]["хп"] + " +3" in page
        saved = ui.buttons()[t["bag_use"]]
        hp = ui.state()["hp"]
    with panel(lang) as ui:
        assert t["bag_applied"] in ui.tap(callback=saved)
        assert ui.state()["hp"] == hp + 3
        assert ui.state()["bag"]["Pass"] == 1 and not ui.state()["bag"]["Mint"]
        assert t["stale"] in ui.tap(callback=saved)


def test_named_shop_requires_current_actor_and_turn(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web gm")
    with closing(App(cfg)) as app:
        web = app.registry.channels["local_web"]
        gm = app.registry.plugins["gm"].instance
        gm.gm_create("port", "Port", "Find the key", "Jo")
        gm.panel_action(
            "port", 0, "records", {"text": "shop: Pier | 24/7\ngoods: Pier | Map | 4"}
        )
        web.game_act({"party": "port", "action": "shop Pier", "hero": "Jo"})
        old = web.game_state("port", "Jo")
        order = {
            "party": "port",
            "action": "shop_buy",
            "shop": "Pier",
            "hero": "Jo",
            "item": "Map",
            "revision": old["revision"],
            "price": 1,
        }
        for patch in (
            {"revision": None},
            {"hero": ""},
            {"revision": old["revision"] - 1},
            {"shop": "Elsewhere"},
        ):
            with pytest.raises(ValueError):
                web.game_act(order | patch)
            assert web.game_state("port", "Jo")["shop_card"] == old["shop_card"]
        web.game_act(order)
        card = web.game_state("port", "Jo")["shop_card"]
        assert card["empty_label"] and not card["goods"] and card["money"] == "8"
        with pytest.raises(ValueError):
            web.game_act(order)


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_pet_panel_reloads_with_single_use_actions(panel, lang):
    with panel(lang) as ui:
        ui.gm.gm_create("bay", "Home", "Find the gate", "Iris")
        ui.gm.panel_action(
            "bay", 0, "records", {"text": "Pet Iris: cat Clover | gentle"}
        )
        enter(ui)
        text = ui.tap(ui.t["btn_profile"])
        assert "Clover" in text and "gentle" in text and "20/100" in text
        feed = ui.buttons()[ui.gm.lines["companion"]["feed"] + " · Clover"]
    with panel(lang) as ui:
        assert ui.t["stale"] in ui.tap(callback=feed, user="73")
        text = ui.tap(callback=feed)
        assert "62/100" in text and ui.state()["pet"]["hunger"] == 0
        play = ui.buttons()[ui.gm.lines["companion"]["play"] + " · Clover"]
        assert ui.t["stale"] in ui.tap(callback=feed)
        assert "65/100" in ui.tap(callback=play)
        assert ui.t["stale"] in ui.tap(callback=play)
        assert ui.state()["pet"]["bond"] == 65


def test_pet_actions_require_named_actor_and_revision_on_web(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web gm")
    with closing(App(cfg)) as app:
        web = app.registry.channels["local_web"]
        gm = app.registry.plugins["gm"].instance
        gm.gm_create("port", "Home", "Find the key", "Jo")
        gm.panel_action("port", 0, "hero_add", {"name": "Kai"})
        gm.panel_action(
            "port", 1, "records", {"text": "Pet Jo: dog Max\nPet Kai: fox Ivy"}
        )
        info = web.game_state("port", "Kai")
        action = next(
            q["text"]
            for q in info["quick_moves"]
            if "Ivy" in q["label"] and q["text"] == "pet feed"
        )
        call = {
            "action": action,
            "party": "port",
            "hero": "Kai",
            "revision": info["revision"],
        }
        for patch in [{"hero": ""}, {"revision": None}, {"revision": 1}]:
            with pytest.raises(ValueError):
                web.game_act(call | patch)
        web.game_act(call)
        assert web.game_state("port", "Jo")["pet"]["hunger"] == 20
        assert web.game_state("port", "Kai")["pet"]["hunger"] == 0
        with pytest.raises(ValueError):
            web.game_act(call)
        web.game_say(
            {
                "text": "pet play",
                "party": "port",
                "hero": "Kai",
                "revision": web.game_state("port", "Kai")["revision"],
            }
        )
        assert web.game_state("port", "Kai")["pet"]["bond"] == 65


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_shared_harvest_in_hero_sheets(panel, lang):
    with panel(lang) as ui:
        ui.gm.gm_create("bay", "Home", "Find the gate", "Iris")
        ui.gm.panel_action(
            "bay", 0, "records", {"text": "Harvest: milk 1.75 L\nHarvest: eggs 12"}
        )
        enter(ui)
        text = ui.tap(ui.t["btn_profile"])
        row = ui.state()["harvest_line"]
        assert row in text and "1.75" in row and "12" in row
        state = ui.state()
        assert row in ui.gm.panel_view(state, state)["hero_details"]["state"]


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_neighbors_in_hero_sheets(panel, lang):
    with panel(lang) as ui:
        ui.gm.gm_create("bay", "Home", "Find the gate", "Iris")
        ui.gm.panel_action("bay", 0, "records", {"text": "Neighbors: knock"})
        enter(ui)
        text = ui.tap(ui.t["btn_profile"])
        state = ui.state()
        row = state["neighborhood_line"]
        assert row in text
        assert row in ui.gm.panel_view(state, state)["hero_details"]["state"]


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_recent_rumours_in_hero_sheet(panel, lang):
    with panel(lang) as ui:
        ui.gm.gm_create("bay", "Port", "Find the gate", "Iris")
        ui.gm.gm_npc("bay", "Ada", place="Port")
        ui.gm.panel_action("bay", ui.state()["revision"], "records", {
            "text": "Hearsay Iris: start: Iris found a lantern\nHearsay Iris: deny: lantern"
        })
        enter(ui)
        text = ui.tap(ui.t["btn_profile"])
        assert ui.gm.lines["hearsay"]["denied"] in text and "Iris found a lantern" in text


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_family_support_in_hero_sheet(panel, lang):
    with panel(lang) as ui:
        ui.gm.gm_create("bay", "Port", "Find the gate", "Iris")
        ui.gm.gm_npc("bay", "Ada", place="Port")
        ui.gm.panel_action("bay", ui.state()["revision"], "records", {
            "text": "Family Iris: Ada | mother\nFamily Iris: Ada: warmth +12"
        })
        enter(ui)
        text = ui.tap(ui.t["btn_profile"])
        assert ui.gm.lines["kinship"]["warmth"] + " 52" in text
        assert text.count("Ada") == 1


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_household_on_shared_sheet(panel, lang):
    with panel(lang) as ui:
        ui.gm.gm_create("bay", "Port", "Find the gate", "Iris")
        ui.gm.panel_action("bay", 0, "records", {"text": "Household: tradition | Evening tea"})
        enter(ui)
        text = ui.tap(ui.t["btn_profile"])
        assert ui.gm.lines["household"]["title"] in text
        assert text.count("Evening tea") == 1


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_recover_family_from_telegram_profile(panel, lang):
    with panel(lang) as ui:
        ui.gm.gm_create("bay", "Port", "Find the gate", "Iris")
        ui.gm.gm_npc("bay", "Ada", place="Port")
        line = {"en": "Ada is your adoptive mother.", "ru": "Ada — твоя мать.",
                "ja": "Adaはあなたの養母です。", "zh": "Ada是你的养母。"}[lang]
        ui.gm.panel_action("bay", ui.state()["revision"], "records", {"text": "fact: " + line})
        enter(ui)
        ui.tap(ui.t["btn_profile"])
        t = ui.gm.lines["recovery"]
        preview = ui.tap(t["title"])
        assert "Iris · Ada" in preview and not ui.state().get("kinship")
        label = t["apply"] + " · " + t["family"]
        callback = ui.buttons()[label]
        assert t["family"] + " +1" in ui.tap(callback=callback)
        assert label not in ui.buttons()
        before = ui.state()
        assert before["kinship"]["Ada"]["role"] == ("mother" if lang == "ru" else "adoptive_mother")
        ui.tap(callback=callback)
        assert ui.state()["revision"] == before["revision"]


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_name_decision_in_private_profile(panel, lang):
    with panel(lang) as ui:
        ui.gm.gm_create("bay", "Port", "Find the gate", "Iris")
        ui.gm.gm_npc("bay", "Ada West")
        ui.gm.panel_action("bay", ui.state()["revision"], "edit", {
            "op": "romance", "name": "Ada West", "status": "брак"
        })
        enter(ui)
        ui.tap(ui.t["btn_profile"])
        labels = ui.gm.lines["surname"]
        ui.tap(labels["issue"])
        cb = ui.buttons()[labels["take"] + " · West"]
        result = ui.tap(callback=cb)
        assert labels["mismatch"] in result and "Iris West" in result
        assert labels["update"] in ui.buttons()
        assert labels["mismatch"] not in ui.tap(labels["update"])
        revision = ui.gm._read("bay")["turn"]
        ui.tap(callback=cb)
        assert ui.gm._read("bay")["turn"] == revision


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_private_contact_map(panel, lang):
    with panel(lang) as ui:
        ui.gm.gm_create("bay", "Port", "Find the gate", "Iris")
        for who in ("Ada", "Bo", "Ren"):
            ui.gm.gm_npc("bay", who)
        enter(ui)
        ui.tap(ui.t["btn_profile"])
        labels = ui.gm.lines["knowledge"]
        c = labels["contacts"]
        ui.tap(c["title"])
        for target, role in [("Bo", "friend"), ("Ren", "enemy")]:
            ui.tap(c["add"])
            ui.tap("Ada")
            ui.tap(target)
            ui.tap(labels["roles"][role])
            result = ui.tap(c["tone"][0])
            assert f"Ada → {target}" in result
        assert c["rivals_title"] in result
        before = ui.state()["revision"]
        ui.tap(c["drop"])
        preview = ui.tap("Ada")
        assert "Ada → Bo" in preview and "Ada → Ren" in preview
        assert ui.state()["revision"] == before
        cb = ui.buttons()[c["confirm"]]
        assert c["empty"] in ui.tap(callback=cb)
        assert ui.state()["revision"] == before + 1
        ui.tap(callback=cb)
        assert ui.state()["revision"] == before + 1


@pytest.mark.parametrize("lang,head,spoken", [
    ("ru", "Знает Ада", "Ада знает"), ("en", "Knows Ада", "Ада knows"),
    ("ja", "知識 Ада", "Адаが知っている"), ("zh", "知情 Ада", "Ада知道"),
])
def test_play_witness_notes_from_private_chat(panel, lang, head, spoken):
    with panel(lang) as ui:
        ui.gm.gm_create("bay", "Port", "Find the gate", "Iris")
        ui.gm.gm_npc("bay", "Ада")
        enter(ui)
        ui.tap(ui.t["btn_sit"])
        ui.tap(reply=head+"：Map")
        assert ui.state()["simulation"]["knowledge"]["Ада"][0]["факт"] == "Map"
        ui.tap(reply=spoken+": Bell")
        assert len(ui.state()["simulation"]["knowledge"]["Ада"]) == 2
        ui.tap(reply=spoken+": -")
        assert not ui.state()["simulation"]["knowledge"]


@pytest.mark.parametrize("lang,head,raw", [
    ("ru", "Эмоция", "волнуется | 2 часа"), ("en", "Emotion", "nervous | 2h"),
    ("ja", "感情", "緊張 | 2時間"), ("zh", "情绪", "紧张 | 2小时"),
])
def test_play_contact_mood_from_private_chat(panel,lang,head,raw):
    with panel(lang) as ui:
        ui.gm.gm_create("bay", "Port", "Find the gate", "Iris")
        ui.gm.gm_npc("bay", "Ada")
        enter(ui)
        ui.tap(ui.t["btn_sit"])
        before=ui.state()["simulation"]["minutes"]
        ui.tap(reply=f"{head} Ada：{raw}")
        s=ui.state()["simulation"]
        assert s["minutes"]==before
        assert s["emotions"]["Ada"][0]["remaining_minutes"]==120
        ui.tap(reply=f"{head} Ada: -")
        assert not ui.state()["simulation"]["emotions"]


@pytest.mark.parametrize("lang,head,phrase", [
    ("ru", "Реплика", "«Жди на причале»"), ("en", "Quote", '"Wait on the pier"'),
    ("ja", "台詞", "「桟橋で待って」"), ("zh", "台词", "“在码头等我”"),
])
def test_play_contact_quote_from_private_chat(panel,lang,head,phrase):
    with panel(lang) as ui:
        ui.gm.gm_create("bay", "Port", "Find the gate", "Iris")
        ui.gm.gm_npc("bay", "Ada")
        enter(ui)
        ui.tap(ui.t["btn_sit"])
        before=ui.state()["simulation"]["minutes"]
        ui.tap(reply=f"{head} Ada：{phrase}")
        assert ui.state()["simulation"]["recent_lines"]["Ada"]==[phrase[1:-1]]
        assert ui.state()["simulation"]["minutes"]==before
        ui.tap(reply=f"{head} Ada: —")
        assert not ui.state()["simulation"]["recent_lines"]


@pytest.mark.parametrize("lang,head,trip,back", [
    ("ru", "Делает", "уехала на 2 дня", "вернулась домой"),
    ("en", "Activity", "away for 2 days", "back home"),
    ("ja", "行動", "2日間の出張", "帰宅した"),
    ("zh", "活动", "出差2天", "回家了"),
])
def test_play_contact_trip_from_private_chat(panel,lang,head,trip,back):
    with panel(lang) as ui:
        ui.gm.gm_create("bay", "Port", "Find the gate", "Iris")
        ui.gm.gm_npc("bay", "Ada")
        enter(ui)
        ui.tap(ui.t["btn_sit"])
        before=ui.state()["simulation"]["minutes"]
        ui.tap(reply=f"{head} Ada：{trip}")
        sim=ui.state()["simulation"]
        assert sim["absent"]["Ada"]["until"]==before+2880
        assert "Ada" not in sim["nearby"] and sim["minutes"]==before
        ui.tap(reply=f"{head} Ada: {back}")
        assert "Ada" in ui.state()["simulation"]["nearby"]


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_play_introductions_from_private_chat(panel, lang):
    with panel(lang) as ui:
        ui.gm.gm_create("bay", "Port", "Find the gate", "Iris")
        ui.gm.gm_npc("bay", "Ada")
        enter(ui)
        ui.tap(ui.t["btn_sit"])
        labels = ui.gm.lines["meetings"]
        before = ui.state()["simulation"]["minutes"]
        ui.tap(reply=labels["example"])
        sim = ui.state()["simulation"]
        assert len(sim["meetings"]) == 1 and "Ada" not in sim["meetings"]
        ui.tap(reply=labels["learn"])
        assert not ui.state()["simulation"]["meetings"]
        ui.tap(reply=labels["forget"])
        sim = ui.state()["simulation"]
        assert len(sim["meetings"]) == 2 and sim["minutes"] == before


@pytest.mark.parametrize("lang,head", [("ru", "Знакомец"), ("en", "Contact"), ("ja", "知人"), ("zh", "熟人")])
def test_contact_scores_in_private_chat(panel, lang, head):
    with panel(lang) as ui:
        ui.gm.gm_create("bay", "Port", "Find the gate", "Iris")
        ui.gm.gm_npc("bay", "Ada")
        enter(ui)
        ui.tap(ui.t["btn_sit"])
        before = ui.state()["simulation"]["minutes"]
        ui.tap(reply=f"{head} Ada: +45, map")
        assert ui.state()["npcs"]["Ada"]["trust"] == 1.5
        ui.tap(reply=f"{head} Ada：−21, storm")
        assert ui.state()["npcs"]["Ada"]["trust"] == -0.6
        assert ui.state()["simulation"]["minutes"] == before


@pytest.mark.parametrize("lang,head", [("en", "Address"), ("ru", "Обращение"), ("ja", "呼び方"), ("zh", "称呼")])
def test_address_in_private_chat(panel, lang, head):
    with panel(lang) as ui:
        ui.gm.gm_create("bay", "Port", "Find the gate", "Iris")
        ui.gm.gm_npc("bay", "Ada")
        enter(ui)
        ui.tap(ui.t["btn_sit"])
        before = ui.state()["simulation"]["minutes"]
        ui.tap(reply=f"{head} Ada：Beacon | Pilot")
        ui.tap(reply=f"{head} Ada: - | Captain")
        assert ui.state()["npcs"]["Ada"]["address"] == {"to_contact": "Beacon", "to_hero": "Captain"}
        assert ui.state()["simulation"]["minutes"] == before
