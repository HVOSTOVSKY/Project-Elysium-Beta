"""The weekly calendar is a read-only page in the selected hero's clock panel."""

import pytest
from test_game_panels import enter
from test_game_panels import panel as panel


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_calendar_from_clock(panel, lang):
    with panel(lang) as ui:
        gm = ui.gm
        gm.gm_create("bay", "Pier", "Find a pilot", "Iris")
        for i in range(7):
            gm.gm_act("bay", f"event today 07:0{i}|Ferry{i}", i)
        enter(ui)
        t = ui.t
        ui.tap(t["btn_clock"])
        s = ui.state()
        key = s["simulation"]["datebook"]["title"]
        cb = ui.buttons()[key]
        assert t["stale"] in ui.tap(callback=cb, user="73")
        page = ui.tap(callback=cb)
        assert "Ferry0" in page and "Ferry6" not in page
        assert "Ferry6" in ui.tap(t["btn_more"])
        assert ui.state() == s
        enter(ui)
        ui.tap(t["btn_clock"])
        ui.tap(t["clock_event"])
        assert ui.state()["simulation"]["minutes"] == 420
        assert t["stale"] in ui.tap(callback=cb)


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_clock_stops_at_deadline_before_later_appointment(panel, lang):
    with panel(lang) as ui:
        gm = ui.gm
        gm.gm_create("bay", "Pier", "Find a pilot", "Iris")
        gm.gm_act("bay", "deadline 250|Lock gate", 0)
        gm.gm_act("bay", "event today 14:00|Ferry", 1)
        enter(ui)
        t = ui.t
        page = ui.tap(t["btn_clock"])
        assert "Lock gate" in page and "10:10" in page
        cb = ui.buttons()[t["clock_event"]]
        assert t["stale"] in ui.tap(callback=cb, user="73")
        assert ui.state()["simulation"]["minutes"] == 360
        ui.tap(callback=cb)
        state = ui.state()
        assert state["simulation"]["minutes"] == 610 and "Lock gate" in state["last"]
        assert len(state["appointments"]) == 1 and not state["simulation"]["deadlines"]
        assert t["stale"] in ui.tap(callback=cb)
        enter(ui)
        ui.tap(t["btn_clock"])
        ui.tap(t["clock_event"])
        assert ui.state()["simulation"]["minutes"] == 840


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_clock_creates_and_cancels_timer_after_confirmation(panel, lang):
    with panel(lang) as ui:
        gm, t = ui.gm, ui.t
        gm.gm_create("bay", "Pier", "Find a pilot", "Iris")
        enter(ui)
        ui.tap(t["btn_clock"])
        ui.tap(t["btn_timers"])
        assert t["timer_hint"] in ui.tap(t["timer_new"])
        prefix = gm.db.execute("SELECT prefix FROM channel_prompts ORDER BY rowid DESC LIMIT 1").fetchone()[0]
        assert "Ferry" in ui.tap(reply=prefix + " 90 Ferry")
        assert ui.state()["revision"] == 0
        add = ui.buttons()[t["timer_set"]]
        assert t["stale"] in ui.tap(callback=add, user="73")
        ui.tap(callback=add)
        state = ui.state()
        assert state["revision"] == 1 and state["simulation"]["minutes"] == 360
        assert state["simulation"]["deadlines"][0]["до"] == 450
        assert t["stale"] in ui.tap(callback=add)
        enter(ui)
        ui.tap(t["btn_clock"])
        ui.tap(t["btn_timers"])
        ui.tap(next(label for label in ui.buttons() if "Ferry" in label))
        drop = ui.buttons()[t["timer_remove"]]
        assert ui.state()["revision"] == 1
        ui.tap(t["sheet_cancel"])
        assert t["stale"] in ui.tap(callback=drop)
        assert ui.state()["revision"] == 1
        enter(ui)
        ui.tap(t["btn_clock"])
        ui.tap(t["btn_timers"])
        ui.tap(next(label for label in ui.buttons() if "Ferry" in label))
        ui.tap(t["timer_remove"])
        assert not ui.state()["simulation"]["deadlines"]
        assert ui.state()["revision"] == 2
        gm.rewind("bay", 2)
        assert ui.state()["simulation"]["deadlines"][0]["что"] == "Ferry"


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_word_menu_confirmation_actor_and_retry(panel, lang):
    with panel(lang) as ui:
        gm, t = ui.gm, ui.t
        gm.gm_create("bay", "Pier", "Find a pilot", "Iris")
        gm.gm_act("bay", "meet Jo|Map", 0)
        started = ui.state()["simulation"]["minutes"]
        assert started == 361
        enter(ui)
        ui.tap(t["btn_clock"])
        ui.tap(t["btn_words"])
        ui.tap(t["word_new"])
        assert t["word_hint"] in ui.tap("Jo")
        prefix = gm.db.execute("SELECT prefix FROM channel_prompts ORDER BY rowid DESC LIMIT 1").fetchone()[0]
        assert "Ferry" in ui.tap(reply=prefix + " 15 Ferry")
        assert not ui.state()["simulation"]["pledges"]
        submit = ui.buttons()[t["word_save"]]
        assert t["stale"] in ui.tap(callback=submit, user="73")
        assert "Ferry" in ui.tap(callback=submit)
        assert t["stale"] in ui.tap(callback=submit)
        enter(ui)
        ui.tap(t["btn_clock"])
        ui.tap(t["clock_event"])
        assert ui.state()["simulation"]["minutes"] == started + 15
        enter(ui)
        ui.tap(t["btn_clock"])
        page = ui.tap(t["btn_words"])
        assert t["word_due"] in page and "Ferry" in page
        ui.tap(next(label for label in ui.buttons() if "Ferry" in label))
        ui.tap(t["word_break"])
        cb = ui.buttons()[t["word_save"]]
        ui.tap(t["sheet_cancel"])
        assert t["stale"] in ui.tap(callback=cb)
        assert ui.state()["simulation"]["word_scores"] == {}
        enter(ui)
        ui.tap(t["btn_clock"])
        ui.tap(t["btn_words"])
        ui.tap(next(label for label in ui.buttons() if "Ferry" in label))
        ui.tap(t["word_keep"])
        ui.tap(t["word_save"])
        assert ui.state()["simulation"]["word_scores"] == {"Iris": 60}
        assert "Ferry" in str(ui.state()["npcs"]["Jo"]["facts"])


def test_word_npc_paging_and_stale_confirmation(panel):
    with panel("en") as ui:
        gm, t = ui.gm, ui.t
        gm.gm_create("bay", "Pier", "Find a pilot", "Iris")
        gm.gm_act("bay", "meet Jo|Map", 0)
        for n in range(7):
            gm.gm_act("bay", f"pledge 0||Promise {n}", n+1)
        enter(ui)
        ui.tap(t["btn_clock"])
        assert "Promise 0" not in ui.tap(t["btn_words"])
        assert "Promise 0" in ui.tap(t["btn_more"])
        ui.tap(t["btn_back"])
        ui.tap(t["word_npc"])
        ui.tap("Jo")
        prefix = gm.db.execute("SELECT prefix FROM channel_prompts ORDER BY rowid DESC LIMIT 1").fetchone()[0]
        ui.tap(reply=prefix + " 0 Return")
        ui.tap(t["word_save"])
        data = ui.state()["simulation"]["pledges"][-1]
        assert data["кто"] == "Jo" and data["кому"] == "Iris" and data["до"] == 0
        ui.tap(next(label for label in ui.buttons() if "Return" in label))
        ui.tap(t["word_break"])
        old = ui.buttons()[t["word_save"]]
        gm.gm_act("bay", "wait 1m", 9)
        assert t["stale"] in ui.tap(callback=old)
        assert not ui.state()["simulation"]["word_scores"]


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_visits_from_people_menu_clock_and_replay(panel, lang):
    def guests(ui):
        enter(ui)
        ui.tap(ui.t["btn_people"])
        return ui.tap(ui.t["btn_visits"])

    with panel(lang) as ui:
        gm, t = ui.gm, ui.t
        gm.gm_create("bay", "Pier", "Find a pilot", "Iris")
        gm.gm_act("bay", "event today 09:00|Ferry", 0)
        guests(ui)
        assert t["visit_hint"] in ui.tap(t["visit_new"])
        prefix = gm.db.execute("SELECT prefix FROM channel_prompts ORDER BY rowid DESC LIMIT 1").fetchone()[0]
        assert "Parcel" in ui.tap(reply=prefix + " Courier | Parcel | 30")
        assert not ui.state()["simulation"]["visits"]
        submit = ui.buttons()[t["visit_save"]]
        assert t["stale"] in ui.tap(callback=submit, user="73")
        assert "Parcel" in ui.tap(callback=submit)
        assert t["stale"] in ui.tap(callback=submit)
        assert len(ui.state()["simulation"]["visits"]) == 1
        assert "Parcel" in guests(ui)
        ui.tap(next(k for k in ui.buttons() if "Courier" in k))
        cancelled = ui.buttons()[t["visit_save"]]
        ui.tap(t["sheet_cancel"])
        assert t["stale"] in ui.tap(callback=cancelled)
        guests(ui)
        end = next(value for label, value in ui.buttons().items() if "Courier" in label)
    with panel(lang) as ui:
        t = ui.t
        enter(ui)
        assert t["btn_talk"] + " · Courier" in ui.buttons()
        assert "Courier" in ui.tap(t["btn_clock"])
        ui.tap(t["clock_event"])
        sim = ui.state()["simulation"]
        assert sim["minutes"] == 390 and not sim["visits"]
        assert t["stale"] in ui.tap(callback=end)
        enter(ui)
        assert t["btn_talk"] + " · Courier" not in ui.buttons()
        ui.tap(t["btn_clock"])
        ui.tap(t["btn_words"])
        assert t["word_npc"] not in ui.buttons()
        assert ui.state()["simulation"]["datebook"]["next_event"]["at"] == 540


def test_guest_confirmation_checks_campaign_identity(panel):
    with panel() as ui:
        t, gm = ui.t, ui.gm
        gm.gm_create("bay", "Dock", "Wait", "Iris")
        gm.gm_act("bay", "visit open|Jo|Haircut", 0)
        gm.gm_act("bay", "visit open|Bo|Delivery", 1)
        enter(ui)
        ui.tap(t["btn_people"])
        ui.tap(t["btn_visits"])
        ui.tap(t["visit_all"])
        submit = ui.buttons()[t["visit_save"]]
        with gm.db.transaction():
            gm.db.execute("UPDATE gm_campaign SET world=json_set(world,'$.created_at','other')")
        assert t["stale"] in ui.tap(callback=submit)
        assert len(ui.state()["simulation"]["visits"]) == 2


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_court_preview_and_confirm_only_once(panel, lang):
    with panel(lang) as ui:
        gm, t = ui.gm, ui.t
        gm.gm_create("bay", "Pier", "Find a pilot", "Iris")
        enter(ui)
        assert t["btn_court"] not in ui.buttons()
        gm.gm_act("bay", "steal", 0)
        enter(ui)
        before = ui.state()
        card = before["justice"]
        assert "15/100" in ui.tap(t["btn_court"])
        offer = card["choices"]["fine"]
        assert str(card["fine"]) in ui.tap(offer["label"])
        cancelled = ui.buttons()[card["confirm"]]
        ui.tap(t["sheet_cancel"])
        assert t["stale"] in ui.tap(callback=cancelled)
        assert before == ui.state()
        enter(ui)
        ui.tap(t["btn_court"])
        ui.tap(offer["label"])
        submit = ui.buttons()[card["confirm"]]
        assert t["stale"] in ui.tap(callback=submit, user="73")
        assert offer["label"] in ui.tap(callback=submit)
        after = ui.state()
        assert after["simulation"]["debt"] == card["debt"]
        assert t["stale"] in ui.tap(callback=submit) and ui.state() == after


def test_court_amount_and_changed_party_identity(panel):
    with panel() as ui:
        gm, t = ui.gm, ui.t
        gm.gm_create("bay", "Pier", "Find a pilot", "Iris")
        gm.gm_act("bay", "steal", 0)
        enter(ui)
        before = ui.state()
        card = before["justice"]
        ui.tap(t["btn_court"])
        ui.tap(card["choices"]["bribe"]["label"])
        prefix = gm.db.execute("SELECT prefix FROM channel_prompts ORDER BY rowid DESC LIMIT 1").fetchone()[0]
        assert "4" in ui.tap(reply=prefix + " 4")
        assert ui.state() == before
        ui.tap(card["confirm"])
        assert ui.state()["coins"] == before["coins"] - 4
        enter(ui)
        ui.tap(t["btn_court"])
        ui.tap(card["choices"]["free"]["label"])
        submit = ui.buttons()[card["confirm"]]
        with gm.db.transaction():
            gm.db.execute("UPDATE gm_campaign SET world=json_set(world,'$.created_at','other')")
        assert t["stale"] in ui.tap(callback=submit)
        assert ui.state()["simulation"]["law"]["дело"]
