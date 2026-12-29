"""Public campaigns exercise rules from the original GM against the persistent store."""

import json
from types import SimpleNamespace

import pytest

from ely.core.store import Store
from plugins.gm.plugin import GameMaster


@pytest.fixture()
def gm(tmp_path):
    game = GameMaster()
    store = Store(tmp_path / "party.db")
    game.setup(SimpleNamespace(store=store))
    game.gm_create("port", "Harbour", "Find the pilot", "Iris")
    try:
        yield game
    finally:
        store.db.close()


def state(gm):
    return json.loads(gm.gm_state("port"))


def step(gm, action):
    revision = state(gm)["revision"]
    data = json.loads(gm.gm_act("port", action, revision))
    assert data.get("revision") == revision + 1, (action, data.get("error"))
    return data


def reject(gm, action):
    before = state(gm)
    assert "error" in json.loads(gm.gm_act("port", action, before["revision"]))
    assert state(gm) == before


def test_calendar_minute_deadline_and_one_shot(gm):
    step(gm, "date 2024-02-28")
    step(gm, "deadline 45|Ferry")
    before = step(gm, "wait 44m")
    assert before["minute"] == 44
    assert before["simulation"]["deadlines"]
    assert "Ferry" in step(gm, "wait 1m")["last"]
    after = step(gm, "wait 18")
    assert "Ferry" not in after["last"]
    assert after["simulation"]["date"] == "29.02.2024"
    assert not after["simulation"]["deadlines"]
    assert after["simulation"]["weather"] == state(gm)["simulation"]["weather"]
    reject(gm, "wait 0m")
    reject(gm, "date 2023-02-29")
    reject(gm, "deadline -60|Ferry")


def test_justice_probation_and_service(gm):
    step(gm, "steal")
    assert "кража" in state(gm)["simulation"]["law"]["дело"]
    verdict = step(gm, "court probation")["simulation"]["law"]
    assert "кража" in verdict["судимость"] and not verdict.get("дело")
    assert verdict["срок"]["вид"] == "probation"
    reject(gm, "court fine")
    step(gm, "wait 22:00")
    assert (
        "нарушение комендантского часа"
        in step(gm, "travel Dock")["simulation"]["law"]["дело"]
    )
    assert step(gm, "court service")["simulation"]["law"]["срок"]["смен"] == 7
    assert step(gm, "wait 24")["simulation"]["law"]["срок"]["смен"] == 6


def test_bank_and_forced_debt_are_atomic(gm):
    assert step(gm, "deposit 11")["coins"] == 1
    assert step(gm, "buy")["simulation"]["account"] == 9
    reject(gm, "withdraw 10")
    assert step(gm, "withdraw 9")["coins"] == 9
    reject(gm, "deposit -2")
    step(gm, "steal")
    fine = step(gm, "court fine")
    assert fine["simulation"]["debt"] > 0 and fine["coins"] == 0
    debt = fine["simulation"]["debt"]
    step(gm, "work")
    assert step(gm, "repay 3")["simulation"]["debt"] == debt - 3
    assert json.loads(gm.gm_story("port"))["simulation"]["debt"] == debt - 3


def test_sickness_and_admission(gm):
    step(gm, "illness грипп|2")
    assert step(gm, "wait 24")["simulation"]["disease"]["стадия"] == "остро"
    assert step(gm, "admit 2")["simulation"]["ward"]
    reject(gm, "travel Dock")
    mid = step(gm, "rest 24")
    assert mid["simulation"]["disease"]["стадия"] == "затихает"
    end = step(gm, "rest 24")
    assert not end["simulation"]["ward"] and not end["simulation"]["disease"]
    assert end["hp"] == end["max_hp"] and end["hunger"] == 0
    reject(gm, "hospital")


def test_deadline_crossing_treatment_and_subday_bleeding(gm):
    step(gm, "deadline 90|Storm")
    step(gm, "illness простуда|1")
    assert "Storm" in step(gm, "hospital")["last"]
    assert not state(gm)["simulation"]["disease"]
    step(gm, "injury wrist|2")
    health = state(gm)["hp"]
    for _ in range(5):
        step(gm, "wait 1m")
    assert state(gm)["hp"] == health
    assert step(gm, "wait 55m")["hp"] < health
    assert step(gm, "heal")["bleed"] == 0


def test_routines_observe_game_clock_and_travel(gm):
    step(gm, "meet Kit|Buy tea")
    step(gm, "travel Station")
    step(gm, "schedule Kit|06:00=Harbour;10:00=Station")
    assert state(gm)["npcs"]["Kit"]["location"] == "Harbour"
    reject(gm, "talk Kit")
    step(gm, "wait 09:59")
    assert "Buy tea" in step(gm, "talk Kit")["last"]
    step(gm, "wait 20")
    reject(gm, "talk Kit")
    reject(gm, "schedule Kit|12:00=Unknown")


def test_habit_relapse_and_daily_progress(gm):
    step(gm, "habit ember")
    step(gm, "relapse ember")
    first = state(gm)["simulation"]["dependence"]["ember"]
    after = step(gm, "wait 24")["simulation"]["dependence"]["ember"]
    assert after["тяга"] == first["тяга"] + 12
    assert after["срывов"] == 1
    reject(gm, "habit unknown")


def test_older_saves_and_hospital_time(gm):
    from plugins.gm.campaigns import advance

    game = gm._read("port")
    game.pop("seed")
    game.pop("minute")
    assert advance(game, "wait 1m", gm.lines)["minute"] == 1
    step(gm, "deadline 90|Storm")
    step(gm, "injury heel|1")
    assert "Storm" in step(gm, "hospital")["last"]
    assert "Storm" not in step(gm, "wait 1m")["last"]


def test_registered_shift_wage_seniority_and_place(gm):
    step(gm, "date 2024-04-08")
    job = step(gm, "hire бариста")
    assert job["simulation"]["job"]["site"] == "кофейня"
    reject(gm, "shift")
    step(gm, "travel кофейня")
    reject(gm, "shift")
    step(gm, "wait 08:00")
    first = step(gm, "shift")
    assert first["hour"] == 16 and first["coins"] == 1312
    reject(gm, "shift")
    step(gm, "wait 16")
    second = step(gm, "shift")
    assert second["simulation"]["job"]["experience"] == 2
    assert second["coins"] == 1312 + 1313
    step(gm, "quit")
    reject(gm, "shift")


def test_work_rent_debt_and_room_storage(gm):
    reject(gm, "rent центр|квартира")
    step(gm, "borrow 1000|Kai")
    home = step(gm, "rent центр|квартира")
    assert home["simulation"]["home"]["weekly"] == 450
    assert home["coins"] == 562
    reject(gm, "stash Кухня|ration")
    step(gm, "travel Дом")
    assert step(gm, "stash Кухня|ration")["bag"]["ration"] == 2
    reject(gm, "leavehome")
    assert step(gm, "take Кухня|ration")["bag"]["ration"] == 3
    after = step(gm, "wait 24")
    assert after["simulation"]["debt"] == 1030
    assert step(gm, "leavehome")["simulation"]["home"] is None


def test_recipe_quantities_skill_and_deadline(gm):
    step(gm, "recipe kit|2x ration;bandage|40|Cooking")
    reject(gm, "craft kit")
    gm.gm_skill("port", "Cooking", "mind", "prepare", "Food")
    step(gm, "deadline 40|Bell")
    result = step(gm, "craft kit")
    assert result["bag"] == {"ration": 1, "bandage": 1, "kit": 1}
    assert result["minute"] == 40 and "Bell" in result["last"]
    reject(gm, "craft kit")
    reject(gm, "recipe loop|loop|1")
    reject(gm, "recipe many|ration;ration|0")
    step(gm, "recipe meal|ration;ration|30")
    reject(gm, "craft meal")


def test_sheet_compatibility_and_isolation(gm):
    saved = json.loads(gm.gm_party("river", title="Bridge", tone="Quiet"))
    assert saved["title"] == "Bridge"
    profile = {
        "player": "A",
        "name": "Nia",
        "role": "Scout",
        "strong": "сила",
        "weak": "mind",
        "backstory": "Pilot",
        "hp": 38,
    }
    gm.gm_create("river", **profile)
    actor = json.loads(gm.gm_sheet_show("river", "Nia"))
    assert actor["max_hp"] == 30 and actor["backstory"] == "Pilot"
    assert actor["traits"]["тело"] == 2 and actor["traits"]["ум"] == -1
    before = json.loads(gm.gm_state("river"))
    repeat = json.loads(gm.gm_create("river", **profile))
    assert repeat["result"]["name"] == "Nia"
    assert repeat["result"]["max_hp"] == 30
    collision = gm.gm_create("river", **{**profile, "player": "B"})
    assert json.loads(collision) == {"error": "exists"}
    assert json.loads(gm.gm_state("river")) == before
    assert "Nia" not in gm.gm_sheet("port")
    gm.gm_body("river", "Nia", parts="arm: prosthesis;hand: bandage")
    gm.gm_body("river", "Nia", parts="hand:")
    assert json.loads(gm.gm_sheet_show("river", "Nia"))["conditions"] == {
        "arm": "prosthesis"
    }
    gm.gm_form("river", "Nia", parts="wings: bronze")
    assert "bronze" in gm.gm_sheet_show("river", "Nia")
    gm.gm_form("river", "Nia")
    assert "bronze" not in gm.gm_sheet_show("river", "Nia")


def test_inventory_grants_limit_and_no_duplicate_gear(gm):
    gm.gm_item("port", "Amber flask", who="Iris", about="Empty")
    gm.gm_item("port", "Silver flask", who="Iris")
    before = state(gm)
    with pytest.raises(ValueError):
        gm.gm_item("port", "flask", who="Iris", drop_lowest=True)
    assert before == state(gm)
    gm.gm_item("port", "Amber", who="Iris", drop_lowest=True)
    assert not state(gm)["bag"].get("Amber flask")
    gm.gm_item("port", "Coat", who="Iris", slot="back")
    assert state(gm)["gear"]["back"] == "Coat"
    with pytest.raises(ValueError):
        gm.gm_wear("port", "Iris", "Coat")
    gm.gm_wear("port", "Iris", "Coat", False)
    assert state(gm)["bag"]["Coat"] == 1
    for _ in range(5):
        step(gm, "buy") if state(gm)["coins"] >= 3 else gm.gm_item(
            "port", "ration", "Iris"
        )
    reject(gm, "buy")
    with pytest.raises(ValueError):
        gm.gm_item("port", "ration", "Iris")


def test_encounter_actions_and_bleeding(gm, monkeypatch):
    from plugins.gm import table

    original = table.roll
    monkeypatch.setattr(
        table, "roll", lambda spec, dc=0: original(spec, dc, die=lambda a, b: b)
    )
    s = step(gm, "encounter Guard|18|11|d4")
    assert "attack" in s["actions"] and "travel" not in s["actions"]
    reject(gm, "travel Dock")
    reject(gm, "attack Iris")
    assert step(gm, "attack Guard")["enemies"]["Guard"]["hp"] == 6
    reject(gm, "attack Guard")
    resumed = step(gm, "counter")
    assert resumed["hp"] == 18 and resumed["bleed"] == 1
    assert step(gm, "attack Guard")["initiative"] == []
    assert step(gm, "heal")["bleed"] == 0


def test_rumours_cross_day_and_deny(gm):
    for who in ("Kit", "Kim", "Kal", "Kai"):
        step(gm, "meet " + who)
    step(gm, "travel Isle")
    step(gm, "meet Moth")
    step(gm, "rumor Iris|Missing ship")
    result = step(gm, "wait 24")
    rumor = result["simulation"]["rumors"][0]
    assert len(rumor["heard"]) == 3
    assert "Moth" in rumor["heard"]
    step(gm, "deny 1")
    assert step(gm, "wait 24")["simulation"]["rumors"][0]["denied"]
    reject(gm, "deny 1")


def test_compound_crisis(gm):
    step(gm, "injury arm|2")
    result = step(gm, "illness Fever|2")
    assert result["simulation"]["crises"][0]["key"] == "triage"
    treated = step(gm, "hospital")
    assert not treated["simulation"]["crises"]
    assert treated["crisis_log"][-1]["result"] == "resolved"


def test_panel_time_consumes_alarm_once(gm):
    gm.panel_action("port", 0, "alarm", {"value": "10:00"})
    gm.panel_action("port", 1, "edit", {"op": "time", "value": "+4 ч"})
    after = state(gm)
    assert "alarm" not in after and after["turn"] == 2
    assert after["ledger"]["ходов"] == 2
    assert "10:00" in after["last"]
    assert "⏰" not in step(gm, "wait 24")["last"]


def test_crew_end_combat_on_last_opponent(gm):
    gm.gm_enemy("port", "Red", 5)
    gm.gm_enemy("port", "Blue", 5)
    with pytest.raises(ValueError):
        gm.gm_combat("port", "Blue,Red")
    gm.gm_combat("port", "Iris,Blue,Red")
    gm.gm_damage("port", "Iris", 100)
    assert not state(gm)["initiative"]


def test_bandage_restores_body(gm):
    step(gm, "injury arm|2")
    gm.gm_use("port", "Iris", "bandage")
    assert not state(gm)["wounds"] and not state(gm)["injuries"]


def test_spoken_languages_follow_actual_encounter(gm):
    gm.gm_npc("port", "Elric", who="эльф", wants="Open the vault")

    def edit(op, **data):
        gm.panel_action("port", state(gm)["turn"], "edit", {"op": op, **data})

    edit("lang", value="+ русский")
    step(gm, "look")
    assert not state(gm).get("learning")
    result = step(gm, "talk Elric")
    assert "Open the vault" not in result["last"]
    assert result["learning"]["эльфийский"] == 1
    assert "Elric" in json.loads(gm.gm_story("port"))["speech"]
    edit("langlvl", name="эльфийский", value=64)
    reject(gm, "lesson Elric|драконий")
    lesson = step(gm, "lesson Elric|эльфийский язык")
    assert "эльфийский" in lesson["languages"]
    assert "Open the vault" in step(gm, "talk Elric")["last"]
    assert not json.loads(gm.gm_story("port"))["speech"]


def test_obligation_is_not_cash_and_can_only_be_settled_once(gm):
    step(gm, "meet Jo|Map")
    start = state(gm)
    step(gm, "promise Jo|Return the boat")
    reject(gm, "promise Jo|Return the boat")
    step(gm, "favor Jo|Lead the crew")
    step(gm, "wait 24")
    step(gm, "eat")
    step(gm, "wait 24")
    step(gm, "eat")
    result = step(gm, "wait 24")
    assert "Return the boat" in result["last"] and "Lead the crew" not in result["last"]
    settled = step(gm, "fulfill Jo|Return the boat")
    assert len(settled["simulation"]["promises"]) == 1
    assert settled["coins"] == start["coins"] and settled["npcs"]["Jo"]["trust"] == 1
    reject(gm, "fulfill Jo|Return the boat")
    assert not step(gm, "fulfill Jo|Lead the crew")["simulation"]["promises"]


def test_recurring_birthday_leap_year(gm):
    step(gm, "date 2024-02-28")
    step(gm, "meet Jo|Map")
    reject(gm, "birthday Jo|31.02")
    step(gm, "birthday Jo|29.02")
    assert "Jo" in step(gm, "wait 24")["last"]
    assert "Jo" not in step(gm, "wait 1m")["last"]


def controls(gm, action, **data):
    return gm.panel_action("port", state(gm)["revision"], action, data)


def test_director_selection_cast_and_mode_are_independent(gm):
    controls(gm, "conduct_preset", value="siege")
    controls(gm, "theme_find", value="магия")
    controls(gm, "party_mode")
    controls(gm, "people_mode", value="town")
    story = json.loads(gm.gm_story("port"))
    assert story["direction"]["participants"] == "компания"
    assert story["direction"]["themes"] == ["Магия"]
    assert "Дефицит ресурсов" in story["direction"]["style"]
    assert state(gm)["freeplay"]
    assert len(story["npcs"]) == 6
    step(gm, "talk Рэй")
    controls(gm, "people_drop")
    assert list(state(gm)["npcs"]) == ["Рэй"]
    controls(gm, "conduct_reset")
    assert not json.loads(gm.gm_story("port"))["direction"]["style"]
    with pytest.raises(ValueError):
        controls(gm, "theme_toggle", value="unknown")


def test_game_records_commit_together_and_history_sync(gm):
    before = state(gm)
    with pytest.raises(ValueError):
        controls(gm, "records", text="факт: The map is old\nwrong: broken")
    assert state(gm) == before
    controls(
        gm,
        "records",
        text="факт: The map is old\nзадание: Repair|Shore|Find wood;Build",
    )
    assert (
        len(state(gm)["quests"]) == 1
        and state(gm)["lore"][0]["text"] == "The map is old"
    )
    step(gm, "travel Pier")
    controls(gm, "history_sync")
    controls(gm, "history_sync")
    assert state(gm)["achievements"] == ["Первый переход"]


def test_rename_keeps_account_health_and_initiative(gm):
    step(gm, "deposit 5")
    condition = step(gm, "illness Fever|2")["simulation"]["disease"]
    step(gm, "encounter Guard|8|10|d4")
    controls(gm, "edit", op="rename", first="Kit")
    after = state(gm)
    assert after["name"] == "Kit" and after["initiative"] == ["Kit", "Guard"]
    assert after["simulation"]["account"] == 5
    assert after["simulation"]["disease"] == condition
    controls(gm, "edit", op="d20")
    assert step(gm, "attack Guard")["rolls"][0]["critical"]


def test_hero_styling_and_fantasy_changes(gm):
    controls(gm, "edit", op="makeup", look="вечерний")
    controls(gm, "edit", op="makeup", slot="веки", perm=1)
    controls(gm, "edit", op="makeup", wash=1)
    assert state(gm)["cosmetics"] == {"веки": "графит"}
    controls(gm, "body_art", kind="tattoo", text="Маяк")
    assert state(gm)["marks"][0]["until"] == 8
    controls(gm, "fix", code="artheal")
    assert state(gm)["marks"][0]["until"] == 1
    controls(gm, "edit", op="racetf", value="elf", pace="быстро")
    step(gm, "wait 24")
    assert state(gm)["transition"]["stage"] == 1
    controls(gm, "edit", op="racectl", value="пауза")
    step(gm, "eat")
    step(gm, "wait 24")
    assert state(gm)["transition"]["stage"] == 1
    controls(gm, "edit", op="racectl", value="+1")
    controls(gm, "edit", op="racectl", value="+1")
    assert state(gm)["race"] == "elf"
    controls(gm, "edit", op="racectl", value="прежнее")
    assert state(gm)["race"] == "human"


def test_classic_modes_scene_content_and_isolation(gm):
    gm.gm_create("other", "Road", "Find a ship", "Iris")
    before = gm.gm_state("other")
    gm.gm_title("port", "A crossing")
    gm.gm_mode("port", "компания")
    gm.gm_mode("port", "manual")
    assert json.loads(gm.gm_mode("port")) == {
        "mode": "manual",
        "party_mode": "компания",
    }
    assert state(gm)["title"] == "A crossing"
    gm.gm_backstory("port", "Iris", "Pilot")
    gm.gm_traits("port", "Iris", 3, 3, 3, 3)
    assert list(state(gm)["traits"].values()) == [1, 1, 1, 1]
    gm.gm_traits("port", "Iris", 3, -2, 2, 1)
    check = json.loads(gm.gm_check("port", "Iris", "нрав"))["result"]
    assert check["modifier"] == 1
    gm.gm_place("port", "Shore", ways="Island")
    assert "Island" in json.loads(gm.gm_places("port"))["map"]["Shore"]["exits"]
    gm.gm_npc("port", "Pilot", wants="Keys")
    assert json.loads(gm.gm_npcs("port"))["Pilot"]["motive"] == "Keys"
    gm.gm_thing("port", "Pass", who="Iris")
    assert "Pass" in json.loads(gm.gm_things("port"))
    gm.gm_scene("port", "Cross the river")
    assert "Cross the river" in str(state(gm)["scene"])
    assert gm.gm_state("other") == before


def test_classic_combat_turns_and_recovery(gm):
    gm.gm_hero("port", "second", "Kit", hp=11)
    gm.gm_enemy("port", "Red", 12)
    assert json.loads(gm.gm_enemies("port"))["Red"]["hp"] == 12
    gm.gm_combat("port", "Iris,Red,Kit")
    gm.gm_turn("port")
    assert state(gm)["initiative"] == ["Red", "Kit", "Iris"]
    gm.gm_damage("port", "Kit", 15)
    assert state(gm)["initiative"] == ["Red", "Iris"]
    gm.gm_combat_end("port")
    gm.gm_enemies_clear("port")
    assert not json.loads(gm.gm_enemies("port"))
    result = json.loads(gm.gm_death_save("port", "Kit"))["result"]
    assert len(result["dice"]) == 3
    if result["stood"]:
        gm.gm_damage("port", "Kit", 1)
    with pytest.raises(ValueError):
        gm.gm_revive("port", "Kit", "Missing")
    gm.gm_revive("port", "Kit", "bandage", hp=50)
    assert state(gm)["heroes"]["Kit"]["hp"] == 11
    assert state(gm)["bag"]["bandage"] == 1
    controls(gm, "edit", op="skill", name="First aid", value=50)
    gm.gm_damage("port", "Kit", 11)
    gm.gm_revive("port", "Kit", "First aid", 4)
    assert state(gm)["heroes"]["Kit"]["hp"] == 4


def test_activity_ledger_scopes_rewrites_and_undo(gm):
    from ely.core.scope import reset_scope, set_scope
    from plugins.will.diary import campaign_totals

    now = 10**11

    def totals():
        return [tuple(x) for x in campaign_totals(gm.ctx.store, ["default"], 0, now)]

    step(gm, "work")
    step(gm, "wait 30m")
    assert totals() == [("Harbour", 2)]
    gm.rewind("port", 2, "rest")
    assert totals() == [("Harbour", 2)]
    gm.rewind("port", 3)
    assert totals() == [("Harbour", 1)]
    token = set_scope("visitor")
    try:
        gm.gm_create("port", "Another game")
        step(gm, "look")
    finally:
        reset_scope(token)
    assert totals() == [("Harbour", 1)]
    assert campaign_totals(gm.ctx.store, [], 0, now) == []


def test_long_running_campaign_restarts_and_caps_history(tmp_path):
    path = tmp_path / "journey.sqlite"
    for day in range(18):
        store = Store(path)
        gm = GameMaster()
        gm.setup(SimpleNamespace(store=store))
        try:
            if day == 0:
                gm.gm_create("port", "Harbour", "Journey", "Iris")
                step(gm, "date 2024-12-20")
                step(gm, "meet Jo|Watch the river")
                step(gm, "deposit 6")
            for action in (
                "work",
                "work",
                "buy",
                "eat",
                "talk Jo",
                "wait 8",
                "buy",
                "eat",
                "rest 8",
            ):
                step(gm, action)
            data = state(gm)
            assert data["turn"] == 3 + (day + 1) * 9
            assert data["simulation"]["account"] == 6 + data["hour"] // 24
            assert data["coins"] == 6
            assert data["npcs"]["Jo"]["trust"] == min(10, day + 1)
            assert len(data["history"]) == min(60, data["turn"])
            assert not data["ended"]
        finally:
            store.db.close()


def test_classic_calls_require_a_scope_and_explicit_party(gm):
    from ely.core.scope import reset_scope, set_scope

    a = gm.for_campaign("port")
    b = gm.for_campaign("hill")
    with pytest.raises(ValueError):
        gm.for_campaign("")
    assert "error" not in json.loads(b.gm_party("Museum"))
    assert "error" not in json.loads(b.gm_create("Guest", "Iris", "Scout"))
    a.gm_thing("Coat", "Green", "back", False, True, "ум=1", "clothes", "Iris")
    a.gm_item("Coat", "Iris", False)
    a.gm_body("Iris", "arm:bruise;leg:cast")
    a.gm_form("Iris", "Raven")
    assert state(gm)["conditions"] == {"arm": "bruise", "leg": "cast"}
    assert json.loads(a.gm_bonuses("Iris"))["ум"] == 1
    assert json.loads(b.gm_bonuses("Iris"))["ум"] == 0
    assert state(gm)["form"] == "Raven"
    a.gm_form("Iris", "arm:; Wings:Silver")
    assert state(gm)["conditions"] == {"leg": "cast", "Wings": "Silver"}
    with pytest.raises(ValueError):
        a.gm_form("Iris", "arm:brace;bad")
    assert "arm" not in state(gm)["conditions"]
    assert json.loads(gm.gm_state("hill"))["tone"] == "пополам"
    before = state(gm)
    with pytest.raises(TypeError):
        a.gm_thing("Broken", campaign="hill")
    with pytest.raises(TypeError):
        a.gm_portrait("Iris", render=True)
    with pytest.raises(AttributeError):
        a.gm_act("work", 5)
    token = set_scope("telegram:90")
    call = a.gm_scene
    try:
        with pytest.raises(PermissionError):
            call("Forbidden")
    finally:
        reset_scope(token)
    assert state(gm) == before


@pytest.mark.parametrize("through_model", [False, True])
def test_classic_table_from_creation_to_revival(gm, through_model):
    import inspect

    from ely.core.llm import Reply, ToolCall
    from plugins.gm.table_tools import request, review

    table = gm.for_campaign("airship")
    seen = set()

    def call(action, *args):
        seen.add("gm_" + action)
        fn = getattr(table, "gm_" + action)
        if through_model:
            if action == "party":
                fn(*args)
                args = ()
            params = dict(inspect.signature(fn).bind(*args).arguments)
            reply = Reply(tool_calls=[ToolCall("test", "gm_" + action, params)])
            gm.ctx.llm = SimpleNamespace(chat=lambda *a, **kw: reply)
            decision = request(gm, "airship", action)
            if "token" in decision:
                decision = review(gm, "airship", "apply", decision["token"])
            assert decision.get("tool") == "gm_" + action, decision
            result = decision["value"]
        else:
            result = json.loads(fn(*args))
        assert "error" not in result, (action, result)
        return result

    call("party", "Aboard")
    call("create", "Captain", "Sky", "Pilot")
    call("hero", "Mechanic", "Ray", "Engineer")
    call("title", "Airship")
    call("freeplay", True)
    call("mode", "group")
    call("scene", "The engine stops")
    call("backstory", "Sky", "Trained at the academy")
    call("traits", "Sky", 2, 1, 1, 0)
    call("look", "Sky", "Blue jacket")
    call("body", "Sky", "arm:brace")
    call("form", "Sky", "Disguise")
    assert "Blue jacket" in call("portrait", "Sky", "Storm")["prompt"]
    call("resources", "Sky", 8, 1, 3)
    call("place", "Bridge", "Helm", "Hold")
    assert "Bridge" in call("places")["map"]
    call("npc", "Lee", "Radio operator", "Bridge")
    assert "Lee" in call("npcs")
    call("clock", "Repair", 4, 1)
    call("note", "The spare key is hidden", "Lee")
    assert "Repair" in call("craft")["open"]
    call("skill", "Flight", "ум", "altitude")
    call("roll", "d6")
    call("check", "Sky", "ум", "d20", "Find route", 8, "Flight")
    call("thing", "Gloves", "Leather", "hands", False, True, "ум=1", "gear", "Sky")
    assert "Gloves" in call("things")
    call("wear", "Sky", "Gloves")
    assert call("bonuses", "Sky")["ум"] == 1
    call("item", "Tool", "Ray")
    call("damage", "Sky", 1)
    call("use", "Sky", "bandage")
    call("enemy", "Pirate", 100, 10, "d4")
    assert "Pirate" in call("enemies")
    call("combat", "Sky,Pirate,Ray")
    call("attack", "Sky", "Pirate")
    call("turn")
    call("combat_end")
    call("enemies_clear")
    call("damage", "Ray", 99)
    if call("death_save", "Ray")["result"]["stood"]:
        call("damage", "Ray", 1)
    call("revive", "Ray", "bandage", 4)
    call("sheet")
    call("sheet_show", "Ray")
    world = json.loads(gm.gm_state("airship"))
    assert world["heroes"]["Ray"]["hp"] == 4
    assert world["heroes"]["Ray"]["bag"]["Tool"] == 1
    assert world["bag"]["bandage"] == 0
    assert len(seen) == 42
    assert seen == {k for k in dir(table) if k.startswith("gm_")}


def test_appointments_on_leap_day_rewrite_and_batch_failure(gm):
    step(gm, "date 2024-02-28")
    controls(gm, "records", text="событие: 29.02.2024, 10:00 | Concert | Pier | Iris")
    before = state(gm)
    assert "Concert" in before["simulation"]["agenda"][0]
    with pytest.raises(ValueError):
        controls(gm, "records", text="факт: Ticket\nсобытие: 31.02.2024, 09:00 | Bad")
    assert state(gm) == before
    step(gm, "wait 23")
    result = step(gm, "wait 6")
    assert result["last"].count("Concert") == 1
    assert not result["simulation"]["agenda"]
    gm.rewind("port", result["revision"])
    assert "Concert" in state(gm)["simulation"]["agenda"][0]
    assert step(gm, "wait 5")["last"].count("Concert") == 1
    assert "Concert" not in step(gm, "wait 1")["last"]
    minutes = state(gm)["simulation"]["minutes"]
    result = step(gm, "event tomorrow 11:00 | Visit")
    uid = result["appointments"][0]["id"]
    step(gm, "cancel_event " + str(uid))
    assert state(gm)["simulation"]["minutes"] == minutes
    reject(gm, "cancel_event " + str(uid))
    reject(gm, "event today 04:30 | Past")


def test_party_initiative_uses_actual_hero_and_survives_knockout(gm, monkeypatch):
    from plugins.gm import table

    original = table.roll
    monkeypatch.setattr(
        table, "roll", lambda spec, dc=0: original(spec, dc, die=lambda a, b: b)
    )
    gm.gm_hero("port", "two", "Kit", hp=14)
    gm.gm_enemy("port", "Guard", 100, 10, "d6")
    gm.gm_damage("port", "Iris", 25)
    gm.gm_combat("port", "Kit,Guard,Iris")
    before = state(gm)
    assert "error" in json.loads(
        gm._resolve_turn("port", "attack Guard", before["revision"], hero="Iris")
    )
    assert before == state(gm)
    first = step(gm, "attack Guard")
    assert first["history"][-1]["actor"] == "Kit"
    assert json.loads(gm.actor_state("port", "Kit"))["actions"] == []
    assert json.loads(gm.actor_state("port", ""))["name"] == "Iris"
    after = step(gm, "counter")
    assert after["hp"] == 0 and not after["ended"]
    assert after["initiative"] == ["Kit", "Guard"]
    assert "attack" in after["actions"]
    assert json.loads(gm.actor_state("port", ""))["name"] == "Kit"
    assert json.loads(gm.actor_state("port", "Iris"))["actions"] == []
    assert step(gm, "attack Guard")["history"][-1]["actor"] == "Kit"
    assert step(gm, "counter")["heroes"]["Kit"]["hp"] == 2
    step(gm, "retreat")
    assert step(gm, "look")["history"][-1]["actor"] == "Kit"
    gm.gm_revive("port", "Iris", "bandage", 4)
    assert step(gm, "look")["history"][-1]["actor"] == "Iris"


def test_build_local_economy_from_moderator_records(gm):
    controls(
        gm,
        "records",
        text=(
            "магазин: Haven | 24/7\nтовар: Haven | Чай | 4\n"
            "vacancy: Porter | Dock | 6-14 | 65\n"
            "商品: Haven | 包 | 3\n商品: Haven | 茶 | 5"
        ),
    )
    before = state(gm)
    with pytest.raises(ValueError):
        controls(gm, "records", text="shop: East | 9-12\ngoods: East | Rope | -5")
    assert before == state(gm)
    with pytest.raises(ValueError):
        controls(gm, "records", text="магазин: Night | 35-18")
    step(gm, "shop Haven")
    result = step(gm, "purchase Чай")
    assert result["coins"] == before["coins"] - 4 and result["bag"]["Чай"] == 1
    assert step(gm, "hire Porter")["job"]["site"] == "Dock"
    step(gm, "travel Dock")
    reject(gm, "purchase Чай")
    reject(gm, "shop Haven")


def test_six_saved_turns_survive_restart_and_branch(gm):
    for n in range(8):
        step(gm, f"travel Dock{n}")
    gm.setup(gm.ctx)
    assert [r["revision"] for r in gm.snapshots("port", 8)] == [8, 7, 6, 5, 4, 3]
    with pytest.raises(ValueError):
        gm.rewind("port", 8, steps=7)
    before = state(gm)
    with pytest.raises(ValueError):
        gm.rewind("port", 8, "purchase Unknown", steps=3)
    assert state(gm) == before
    gm.rewind("port", 8, steps=3)
    assert state(gm)["location"] == "Dock4"
    assert state(gm)["revision"] == 9
    with pytest.raises(ValueError):
        gm.rewind("port", 8)
    gm.rewind("port", 9, "travel Branch")
    assert state(gm)["location"] == "Branch"
    assert [v["action"] for v in gm.snapshots("port", 10)] == [
        "travel Branch",
        "travel Dock3",
        "travel Dock2",
    ]
    gm.rewind("port", 10, steps=3)
    assert state(gm)["location"] == "Dock1"
    assert not gm.can_undo("port", 11)
    gm.setup(gm.ctx)
    assert gm.snapshots("port", 11) == []
    assert [
        v[0]
        for v in gm.db.execute("SELECT revision FROM gm_activity ORDER BY revision")
    ] == [1, 2]


def test_undo_sheet_change_is_scoped_and_restores_facts(gm):
    from ely.core.scope import reset_scope, set_scope

    gm.gm_note("port", "Map")
    controls(gm, "records", text="fact: Key")
    assert len(json.loads(gm.gm_recall("port"))["facts"]) == 2
    other = set_scope("guest")
    try:
        assert gm.snapshots("port", 2) == []
        with pytest.raises(ValueError):
            gm.rewind("port", 2)
    finally:
        reset_scope(other)
    gm.rewind("port", 2, steps=2)
    assert not json.loads(gm.gm_recall("port"))["facts"]


def test_casting_book_cost_recovery_and_exhaustion(gm):
    reject(gm, "cast Flame")
    gm.gm_resources("port", "Iris", mana=5, mana_max=10)
    for attempt in ("learn Flame|0", "learn Flame|11", "learn Flame|2|Fire|extra"):
        reject(gm, attempt)
    learned = step(gm, "learn Flame|2|Fire")
    assert learned["spells"] == {"flame": {"school": "Fire", "cost": 2}}
    assert learned["mana"] == 6
    reject(gm, "learn FLAME|1")
    assert step(gm, "cast Flame")["mana"] == 4
    empty = step(gm, "cast Frost")
    assert not empty["last_cast"]["known"] and empty["mana"] == 0
    assert empty["rolls"][0]["target"] == 13
    failed = step(gm, "cast Flame")
    assert not failed["last_cast"]["success"] and not failed["rolls"]
    assert step(gm, "wait 56m")["mana"] == 0
    assert step(gm, "wait 1m")["mana"] == 1
    assert step(gm, "rest 6")["mana"] == 10
    assert not step(gm, "forget FLAME")["spells"]


def test_crew_spellcasting_in_battle_and_between_turns(gm, monkeypatch):
    from plugins.gm import table

    original = table.roll
    monkeypatch.setattr(
        table, "roll", lambda spec, dc=0: original(spec, dc, die=lambda a, b: b)
    )
    gm.gm_create("mist", "Vale", "Reach the crypt", "Rey", era="fantasy")
    gm.gm_hero("mist", "two", "Kit")
    data = json.loads(gm.gm_state("mist"))
    assert data["mana"] == data["heroes"]["Kit"]["mana"] == 10
    learned = json.loads(
        gm._resolve_turn("mist", "learn Ice|3", data["revision"], hero="Kit")
    )
    assert "ice" in learned["heroes"]["Kit"]["spells"]
    assert not learned.get("spells")
    gm.gm_enemy("mist", "Shade", 10, 12, "d6")
    gm.gm_combat("mist", "Kit,Shade,Rey")
    rev = json.loads(gm.gm_state("mist"))["revision"]
    for invalid in ("cast Ice|Rey", "cast Ice", "learn Ice|1", "train"):
        assert "error" in json.loads(gm.gm_act("mist", invalid, rev))
    after = json.loads(gm.gm_act("mist", "cast Ice|Shade", rev))
    assert after["heroes"]["Kit"]["mana"] == 7 and after["mana"] == 10
    assert after["heroes"]["Kit"]["last_cast"]["damage"] == 10
    assert not after["initiative"] and after["enemies"]["Shade"]["hp"] == 0


def test_training_time_and_overload(gm):
    for action in ("train 181", "train -20", "train 0m"):
        reject(gm, action)
    before = state(gm)
    short = step(gm, "train 30m")
    assert short["fitness"] == 3 and short["minute"] == before["minute"] + 30
    assert short["needs"]["усталость"] == 6
    assert step(gm, "train 180")["fitness"] == 18
    tired = step(gm, "train 180")
    assert tired["fitness"] == 33 and tired["needs"]["усталость"] == 78
    assert not tired.get("injuries")
    over = step(gm, "train 10")
    assert over["fitness"] == 34 and over["injuries"][-1]["turn"] == over["revision"]
    assert over["wounds"][-1] == over["revision"]


def test_mail_uses_the_game_clock_and_rewinds(gm):
    step(gm, "meet Kai|Repair the bell")
    sent = step(gm, "message Kai|Where are you?")
    assert sent["inbox"][-1]["кому"] == "Kai"
    assert sent["outbox"]["Kai"]["due"] == sent["simulation"]["minutes"] + 15
    early = step(gm, "wait 14m")
    assert len(early["inbox"]) == 1
    arrived = step(gm, "wait 1m")
    assert arrived["inbox"][-1]["от"] == "Kai"
    assert sent["location"] in arrived["inbox"][-1]["текст"]
    assert arrived["inbox"][-1]["в"] == sent["outbox"]["Kai"]["due"]
    json.loads(gm.rewind("port", arrived["revision"]))
    assert state(gm)["outbox"] == sent["outbox"]
    again = step(gm, "wait 60m")
    assert again["inbox"] == arrived["inbox"]
    assert step(gm, "wait 1")["inbox"] == again["inbox"]


def test_mail_between_turns_for_another_hero(gm):
    gm.gm_hero("port", "two", "Kit", hp=12)
    rev = step(gm, "meet Lin|Find the map")["revision"]
    json.loads(gm._resolve_turn("port", "message Lin|Hello", rev, hero="Kit"))
    assert not state(gm).get("inbox")
    arrived = step(gm, "wait 30m")
    assert not arrived.get("inbox")
    assert "✉" not in arrived["last"]
    focused = json.loads(gm.actor_state("port", "Kit"))
    assert "Find the map" in focused["inbox"][-1]["текст"]
    assert not focused["outbox"]


def test_letters_inside_the_game_use_known_facts_and_no_duplicate_reply(gm):
    step(gm, "meet Lin|Investigate the lake")
    step(gm, "rumor Iris|Lost a map")
    step(gm, "message Lin|Any news?")
    first = step(gm, "wait 15m")
    assert "Lost a map" in first["inbox"][-1]["текст"]
    step(gm, "deny 1")
    step(gm, "message Lin|Any news?")
    denial = step(gm, "wait 15m")
    assert "Lost a map" not in denial["inbox"][-1]["текст"]
    step(gm, "promise Lin|Find a map")
    step(gm, "message Lin|Hello")
    assert "Find a map" in step(gm, "wait 1")["inbox"][-1]["текст"]
    step(gm, "message Lin|Where are you?")
    written = step(gm, "reply Lin|At the lake.")
    assert step(gm, "wait 1")["inbox"] == written["inbox"]
    reject(gm, "message Unknown|Hi")


def test_mail_in_fantasy_takes_a_courier(gm):
    gm.gm_create("castle", "Castle", "Keep watch", "Rin", era="fantasy")
    rev = json.loads(gm.gm_state("castle"))["revision"]
    for cmd in ("meet Lee|Get help", "message Lee|Hello", "wait 179m", "wait 1m"):
        s = json.loads(gm.gm_act("castle", cmd, rev))
        assert "error" not in s
        rev = s["revision"]
        if cmd == "wait 179m":
            assert len(s["inbox"]) == 1
    assert len(s["inbox"]) == 2 and s["inbox"][-1]["вид"] == "гонец"


def test_absent_contact_initiates_once_per_goal(gm):
    step(gm, "meet Lee|Show the chart")
    step(gm, "talk Lee")
    step(gm, "talk Lee")
    step(gm, "travel Lake")
    morning = step(gm, "wait 24")
    assert morning["inbox"][-1]["от"] == "Lee"
    assert "Show the chart" in morning["inbox"][-1]["текст"]
    assert step(gm, "wait 24")["inbox"] == morning["inbox"]


@pytest.mark.parametrize("value", ["new sleeve", ""])
def test_sheet_edit_survives_temporary_form_and_preserves_other_fields(gm, value):
    table = gm.for_campaign("port")
    table.gm_body("Iris", "arm:brace;wings:small")
    table.gm_form("Iris", "arm:cloak;wings:large;tail:blue")
    controls(gm, "edit", op="body", key="arm", value=value)
    assert state(gm)["conditions"]["wings"] == "large"
    table.gm_form("Iris", "")
    expected = {"wings": "small"}
    if value:
        expected["arm"] = value
    assert state(gm)["conditions"] == expected


def test_round_order_survives_knockout_rename_revival_and_rewind(gm):
    party = gm.for_campaign("port")
    gm.gm_hero("port", "two", "Kit")
    party.gm_enemy("Guard", 40)
    party.gm_damage("Iris", 100)
    party.gm_combat("Iris,Kit,Guard")
    assert state(gm)["initiative"] == ["Kit", "Guard"]
    assert state(gm)["round_no"] == 1
    controls(gm, "edit", op="rename", first="Rey")
    party.gm_turn()
    assert json.loads(party.gm_sheet())["whose_turn"] == "Guard"
    assert json.loads(gm.gm_story("port"))["round_no"] == 1
    party.gm_revive("Rey", "bandage", 4)
    assert state(gm)["turn_order"] == ["Rey", "Kit", "Guard"]
    assert state(gm)["initiative"] == ["Guard", "Rey", "Kit"]
    advanced = json.loads(party.gm_turn())
    assert advanced["round_no"] == 2 and advanced["whose_turn"] == "Rey"
    restored = json.loads(gm.rewind("port", advanced["revision"]))
    assert restored["combat_label"] == "Round 1 · Guard"
    assert state(gm)["whose_turn"] == "Guard" and state(gm)["round_no"] == 1
    party.gm_damage("Guard", 100)
    assert state(gm)["round_no"] == 0 and state(gm)["turn_order"] == []
    assert not json.loads(party.gm_enemies())
    party.gm_enemy("Guard", 8)
    assert json.loads(party.gm_enemies())["Guard"]["hp"] == 8


def test_encounter_resume_keeps_damage_and_starts_a_new_round(gm):
    action = "encounter Scout|18|10|d4"
    assert step(gm, action)["round_no"] == 1
    gm.gm_damage("port", "Scout", 5)
    assert step(gm, "retreat")["whose_turn"] == ""
    reject(gm, "encounter Scout|40|10|d4")
    assert step(gm, action)["enemies"]["Scout"]["hp"] == 13
    gm.gm_turn("port")
    assert step(gm, "counter")["round_no"] == 2
    gm.gm_combat_end("port")
    assert state(gm)["round_no"] == 0


def test_old_public_save_uses_current_rotation_as_round_one(gm):
    step(gm, "encounter Scout|18|10|d4")
    gm.gm_turn("port")
    saved = gm._read("port")
    for key in ("round_no", "turn_order", "whose_turn"):
        saved.pop(key, None)
    gm.db.execute("UPDATE gm_campaign SET world=?", (json.dumps(saved),))
    assert state(gm)["whose_turn"] == "Scout"
    gm.gm_turn("port")
    assert state(gm)["round_no"] == 1
    gm.gm_turn("port")
    assert state(gm)["round_no"] == 2


@pytest.mark.parametrize("alias", ["Первая помощь", "medicine", "医学", "医療"])
def test_skill_check_uses_bound_trait_synonyms_and_real_level(gm, alias):
    party = gm.for_campaign("port")
    party.gm_traits("Iris", body=1, mind=3)
    controls(gm, "edit", op="skill", name="медицина", value=59)
    check = json.loads(party.gm_check("Iris", "body", skill=alias))["result"]
    assert check["skill"] == "медицина" and check["trait"] == "ум"
    assert check["level"] == 59 and check["modifier"] == 5
    controls(gm, "edit", op="skill", name="medicine", value=60)
    assert (
        json.loads(party.gm_check("Iris", "body", skill=alias))["result"]["modifier"]
        == 6
    )


def test_mastery_needs_no_roll_and_custom_skill_starts_untrained(gm, monkeypatch):
    from plugins.gm import table

    party = gm.for_campaign("port")
    party.gm_traits("Iris", spirit=1)
    party.gm_skill("Signal", "spirit", "flash")
    result = json.loads(party.gm_check("Iris", "spirit", skill="Signal"))["result"]
    assert result["modifier"] == 1 and result["level"] == 0
    controls(gm, "edit", op="skill", name="Signal", value=100)
    monkeypatch.setattr(table, "roll", lambda *a, **k: pytest.fail("rolled at mastery"))
    result = json.loads(party.gm_check("Iris", "body", skill=" signal ", dc=40))[
        "result"
    ]
    assert result["automatic"] and result["success"] and result["dice"] == []
    assert not result["critical"] and result["total"] is None
    before = state(gm)
    with pytest.raises(ValueError):
        party.gm_check("Iris", "mind", skill="Unknown")
    assert state(gm) == before


def test_last_combatant_has_a_save_before_defeat(gm, monkeypatch):
    from plugins.gm import dice, table

    monkeypatch.setattr(table, "death_save", lambda: dice.death_save(die=lambda a, b: b))
    roll = table.roll
    monkeypatch.setattr(table, "roll", lambda spec, dc=0: roll(spec, dc, die=lambda a, b: b))
    controls(gm, "edit", op="hp", value=1)
    step(gm, "encounter Guard|50|10|d4")
    gm.gm_turn("port")
    fallen = step(gm, "counter")
    assert not fallen["ended"] and fallen["actions"] == ["death_save"]
    reject(gm, "work")
    reject(gm, "death_save second")
    saved = step(gm, "death_save")
    assert saved["hp"] == 1 and len(saved["rolls"]) == 3 and not saved["dead"]
    assert saved["minute"] == fallen["minute"] and "look" in saved["actions"]
    reject(gm, "death_save")
    gm.rewind("port", saved["revision"])
    monkeypatch.setattr(table, "death_save", lambda: dice.death_save(die=lambda a, b: a))
    failed = step(gm, "death_save")
    assert failed["dead"] and failed["ended"] and failed["actions"] == []
    reject(gm, "death_save")
    gm.gm_revive("port", "Iris", "bandage", 3)
    assert state(gm)["hp"] == 3 and not state(gm)["ended"] and not state(gm)["dead"]


def test_signed_healing_and_ally_items_respect_death(gm, monkeypatch):
    from plugins.gm import dice, table

    party = gm.for_campaign("port")
    gm.gm_hero("port", "two", "Kit", hp=11)
    party.gm_enemy("Guard", 50)
    party.gm_combat("Iris,Kit,Guard")
    party.gm_damage("Kit", 20)
    party.gm_damage("Kit", -100)
    assert state(gm)["heroes"]["Kit"]["hp"] == 11
    assert state(gm)["initiative"] == ["Iris", "Kit", "Guard"]
    party.gm_damage("Kit", 50)
    monkeypatch.setattr(table, "death_save", lambda: dice.death_save(die=lambda a, b: a))
    party.gm_death_save("Kit")
    with pytest.raises(ValueError):
        party.gm_damage("Kit", -1)
    controls(gm, "edit", op="skill", name="медицина", value=50)
    party.gm_revive("Kit", "первая помощь", 5)
    party.gm_item("Elixir", "Kit")
    party.gm_damage("Iris", 40)
    party.gm_revive("Iris", "Elixir", 3)
    assert state(gm)["hp"] == 3
    assert not state(gm)["heroes"]["Kit"]["bag"].get("Elixir")
    assert state(gm)["initiative"] == ["Kit", "Guard", "Iris"]


def test_large_party_narration_keeps_the_actual_next_turn(gm, monkeypatch):
    captured = []

    def reply(messages, schema, **opts):
        captured.append(json.loads(messages[1]["content"]))
        return {"narration": "The guard steps forward."}

    monkeypatch.setattr(gm.ctx, "llm", SimpleNamespace(chat_json=reply), raising=False)
    monkeypatch.setattr(gm.ctx, "cfg", SimpleNamespace(locale="en"), raising=False)
    for i in range(40):
        gm.gm_npc("port", f"Vendor {i}", who="Pilot", wants="Map " * 65)
    gm.gm_enemy("port", "Guard", 12)
    gm.gm_combat("port", "Iris,Guard")
    gm.gm_turn("port")
    gm.gm_damage("port", "Guard", 3)
    before = state(gm)
    assert len(gm.gm_story("port")) > 14000
    assert "narration" in json.loads(gm.gm_narrate("port"))
    assert captured[0]["round_no"] == 1 and captured[0]["whose_turn"] == "Guard"
    assert captured[0]["combatants"]["Guard"] == 9
    assert "npcs" not in captured[0]
    assert before == state(gm)


def test_original_hero_only_order_and_single_survivor(gm):
    party = gm.for_campaign("port")
    party.gm_combat("Iris")
    assert state(gm)["whose_turn"] == "Iris"
    assert json.loads(party.gm_turn())["round_no"] == 2
    party.gm_combat_end()
    party.gm_hero("B", "Kit")
    party.gm_combat("Iris,Kit")
    party.gm_damage("Kit", 30)
    party.gm_turn()
    assert state(gm)["round_no"] == 2 and state(gm)["initiative"] == ["Iris"]
    party.gm_revive("Kit", "bandage", 4)
    assert state(gm)["initiative"] == ["Iris", "Kit"]
    party.gm_combat_end()
    party.gm_enemy("Blue", 40)
    party.gm_combat("Kit,Iris")
    assert state(gm)["turn_order"] == ["Kit", "Iris", "Blue"]
    assert step(gm, "attack Blue")["whose_turn"] == "Iris"
    party.gm_damage("Blue", 100)
    assert not state(gm)["initiative"]


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_workshop_records_local_materials_and_turn_cost(gm, lang):
    import tomllib
    from pathlib import Path

    with (Path(__file__).resolve().parents[2] / "plugins/gm/voices.toml").open("rb") as source:
        gm.lines["panel"]["goods"] = tomllib.load(source)[lang]["panel"]["goods"]
    labels = gm.lines["panel"]["goods"]
    keyword = {"en": "recipe", "ru": "рецепт", "ja": "レシピ", "zh": "配方"}[lang]
    row = f"Kit|{labels['ration']}×2;{labels['bandage']}|27|Cooking"
    gm.panel_action("port", 0, "records", {"text": f"{keyword}: {row}"})

    def card():
        s = state(gm)
        return gm.panel_view(s, s)["workshop"]["recipes"][0]

    assert not card()["ready"] and "Cooking" in card()["summary"]
    reject(gm, "craft Kit")
    gm.gm_skill("port", "Cooking", "mind", "prepare", "Food")
    assert card()["ready"] and "3/2" in card()["summary"]
    start = state(gm)["simulation"]["minutes"]
    result = step(gm, "craft Kit")
    assert result["simulation"]["minutes"] == start + 27
    assert result["bag"] == {"ration": 1, "bandage": 1, "Kit": 1}
    assert not card()["ready"] and "1/2" in card()["summary"]
    reject(gm, "craft Kit")


def test_workshop_no_partial_loss_and_capacity_after_consumption(gm):
    from plugins.gm.life import recipe_action

    s = {"bag": {"Map": 8, "cloth": 2, "ore": 8}}
    recipe_action(s, "recipe", "Map|cloth|15")
    with pytest.raises(ValueError):
        recipe_action(s, "craft", "Map")
    assert s["bag"] == {"Map": 8, "cloth": 2, "ore": 8}
    recipe_action(s, "recipe", "Kit|cloth|15")
    recipe_action(s, "craft", "Kit")
    assert s["bag"] == {"Map": 8, "cloth": 1, "ore": 8, "Kit": 1}
    reject(gm, "recipe Cake|5x ration;ration x4|30")
    reject(gm, "recipe Cake|0x ration|30")
    assert "recipes" not in state(gm) or not state(gm)["recipes"]


def test_workshop_shared_recipe_and_independent_inventory(gm):
    step(gm, "recipe Kit|ration;bandage|15")
    gm.gm_hero("port", "second", "Finn")
    first = state(gm)
    other = json.loads(gm.actor_state("port", "Finn"))
    assert other["recipes"] == first["recipes"]
    card = gm.panel_view(other, other)["workshop"]["recipes"][0]
    assert card["ready"] == bool(other["bag"].get("ration") and other["bag"].get("bandage"))
    with pytest.raises(ValueError):
        gm.panel_command("port", "workshop_make", {"item": "Kit|other", "hero": "Finn"})
    assert state(gm) == first


def test_workshop_disabled_and_mixed_records_roll_back(gm):
    before = state(gm)
    with pytest.raises(ValueError):
        gm.panel_action("port", 0, "records", {"text": "recipe: Tool|wire|10\nrecipe: Food|0xwire|2"})
    assert state(gm) == before
    step(gm, "recipe Case|ration|10")
    gm.panel_action("port", 1, "system_toggle", {"name": "crafting"})
    hidden = state(gm)
    assert not gm.panel_view(hidden, hidden)["workshop"]
    with pytest.raises(ValueError):
        gm.panel_action("port", hidden["revision"], "records", {"text": "recipe: Kit|ration|10"})
    reject(gm, "recipe Kit|ration|10")
    reject(gm, "craft Case")
    assert state(gm) == hidden
    gm.panel_action("port", hidden["revision"], "system_toggle", {"name": "crafting"})
    assert step(gm, "craft Case")["bag"]["Case"] == 1


@pytest.mark.parametrize("tool,args", [
    ("gm_body", {"who": "Iris", "parts": "arm:brace\nhand:gloves"}),
    ("gm_form", {"who": "Iris", "parts": "arm:sleeve\r\nhand:gloves"}),
    ("gm_thing", {"name": "Gloves", "effects": "ум=1\nдух=1", "who": "Iris"}),
])
def test_multiline_fields_survive_owner_review(gm, tool, args):
    from ely.core.llm import Reply, ToolCall
    from plugins.gm.table_tools import request, review

    before = state(gm)
    reply = Reply(tool_calls=[ToolCall("test", tool, args)])
    gm.ctx.llm = SimpleNamespace(chat=lambda *a, **kw: reply)
    decision = request(gm, "port", "Update equipment")
    assert state(gm) == before
    applied = review(gm, "port", "apply", decision["token"])
    assert applied["tool"] == tool and "error" not in applied["value"]
    updated = gm._read("port")
    if tool == "gm_thing":
        assert len(updated["things"]["Gloves"]["effects"]) == 2
    else:
        assert updated["conditions"]["hand"] == "gloves" and "arm" in updated["conditions"]


def test_repeating_player_name_and_description_are_not_renames(gm):
    bound = gm.for_campaign("port")
    bound.gm_hero("Pilot", "Kai")
    for placeholder in ("новый герой (игрок Pilot)", "New hero [Pilot]", "新しい主人公", "新角色"):
        with pytest.raises(ValueError):
            bound.gm_hero("Pilot", placeholder)
        assert json.loads(bound.gm_create("Pilot", placeholder)).get("error")
    before = state(gm)
    result = json.loads(bound.gm_create("pilot", "KAI"))
    assert result.get("revision") == before["revision"] and state(gm) == before


@pytest.mark.parametrize("tool,args", [
    ("gm_body", {"who": "Iris\nKai", "parts": "hand:gloves"}),
    ("gm_form", {"who": "Iris", "parts": "arm:sleeve\rhand:gloves"}),
    ("gm_thing", {"name": "Gloves", "effects": "ум=1\tдух=1"}),
])
def test_table_review_keeps_unexpected_controls_out(gm, tool, args):
    from ely.core.llm import Reply, ToolCall
    from plugins.gm.table_tools import request

    reply = Reply(tool_calls=[ToolCall("test", tool, args)])
    gm.ctx.llm = SimpleNamespace(chat=lambda *a, **kw: reply)
    with pytest.raises(ValueError):
        request(gm, "port", "Check a draft")
    assert not gm.db.execute("SELECT 1 FROM gm_table_requests").fetchone()
