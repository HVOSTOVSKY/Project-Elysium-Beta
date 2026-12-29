"""Time-limited appointment and work shortcuts, independent of narration."""

import json
from types import SimpleNamespace

import pytest
from test_campaign_employment import act, contract, opened, restore, view
from test_campaign_roads import game as game
from test_campaign_roads import map_out, read, step
from test_work_commute import employ, web


def button(state, index=0):
    card = state["calendar_card"]
    assert card["kind"] == "calendar"
    return {
        "party": "pier",
        "action": "choice_card",
        "tag": card["tag"],
        "index": index,
        "hero": "Iris",
        "revision": state["revision"],
    }


def test_trip_then_wait_until_start(game):
    map_out(game)
    s = step(game, "event today 06:30|Market day|Tower")
    api = web(game)
    card = api.game_state("pier", "Iris")["choice_card"]
    assert card == s["calendar_card"] and "Market day" in card["вопрос"]
    assert "06:13" in card["варианты"][0]["label"]
    packet = button(s)
    for patch in (
        {"index": True},
        {"index": -1},
        {"index": 2},
        {"tag": "calendar-old"},
        {"hero": ""},
        {"revision": None},
    ):
        with pytest.raises(ValueError):
            api.game_act(packet | patch)
    assert read(game) == s
    arrived = api.game_act(packet)
    assert arrived["location"] == "Tower" and arrived["minute"] == 13
    with pytest.raises(ValueError):
        api.game_act(packet)
    finish = api.game_act(button(arrived))
    assert (
        finish["minute"] == 30
        and not finish["appointments"]
        and not finish.get("calendar_card")
    )
    assert finish["coins"] == s["coins"]


def test_affordability_deadline_and_undo(game):
    map_out(game)
    s = step(game, "event today 06:05|Tour|Tower")
    assert not s.get("calendar_card")
    game.panel_action("pier", s["revision"], "edit", {"op": "money", "delta": 2000})
    s = read(game)
    fare = json.loads(game.gm_places("pier"))["trips"]["Tower"]["fast"]
    assert [
        o["label"].startswith(fare["label"]) for o in s["calendar_card"]["варианты"]
    ] == [True]
    t = web(game).game_act(button(s))
    assert (
        t["coins"] == s["coins"] - fare["cost"]
        and t["minute"] == 5
        and not t["appointments"]
    )
    game.rewind("pier", t["revision"])
    assert (
        read(game)["coins"] == s["coins"]
        and read(game)["appointments"] == s["appointments"]
    )
    with pytest.raises(ValueError):
        web(game).game_act(button(s))


def test_window_and_decline(game):
    map_out(game)
    employ(game, schedule="8-17")
    s = step(game, "event today 08:00|Briefing|Port")
    assert not step(game, "wait 29m").get("calendar_card")
    t = step(game, "wait 1m")
    assert len(t["calendar_card"]["варианты"]) == 2
    u = web(game).game_act(button(t, 1))
    assert u["shift_card"] and not u.get("calendar_card") and u["coins"] == s["coins"]
    after = step(game, "shift cancel")
    assert len(after["calendar_card"]["варианты"]) == 1
    assert "Guard" not in after["calendar_card"]["вопрос"]


def test_narrator_cannot_drop_routes(tmp_path):
    restore(tmp_path, [contract("Cook", "9-17", place="Inn")], minute=480, place="Pier")
    with opened(tmp_path) as gm:
        gm.gm_place("bay", "Pier", ways="Dock @ 10m, Inn @ 12m")
        act(gm, "event today 08:30|Market|Dock")
        recorded = {}

        def chat(messages, schema, **kw):
            recorded.update(json.loads(messages[-1]["content"]))
            return {"narration": "The street is quiet.", "choices": ["Look around."]}

        gm.ctx.llm = SimpleNamespace(chat_json=chat)
        gm.gm_mode("bay", "narrated")
        s = act(gm, "wait 1m")
        assert s["choices"] == ["Look around."]
        card = s["calendar_card"]
        assert "Cook" in card["вопрос"] and "Market" in card["вопрос"]
        assert recorded["calendar_actions"] == [o["label"] for o in card["варианты"]]
        assert web(gm).game_state("bay", "Iris")["choice_card"] == card
        kai = view(gm, "Kai")["calendar_card"]
        assert "Cook" not in kai["вопрос"] and "Market" in kai["вопрос"]
        with pytest.raises(ValueError):
            gm.panel_command("bay", "choice_card", button(s) | {"hero": "Kai"})
    with opened(tmp_path) as gm:
        assert view(gm)["calendar_card"] == card


def test_late_shift_and_optional_work_clothes(game):
    map_out(game)
    employ(game, schedule="5-14")
    game.gm_item("pier", "Coat", "Iris", slot="body")
    api = web(game)
    api.game_act(
        {
            "party": "pier",
            "action": "cheat",
            "revision": read(game)["revision"],
            "key": "outfits.save:Рабочая",
        }
    )
    assert len(read(game)["calendar_card"]["варианты"]) == 1
    game.gm_item("pier", "Jacket", "Iris", slot="body")
    s = read(game)
    assert "late" in s["calendar_card"]["вопрос"].lower()
    assert len(s["calendar_card"]["варианты"]) == 2 and s["gear"]["body"] == "Jacket"
    t = api.game_act(button(s, 1))
    assert (
        t["gear"]["body"] == "Coat" and t["shift_card"] and not t.get("calendar_card")
    )
    assert (
        s["coins"] == t["coins"]
        and t["minute"] == s["minute"]
        and t["location"] == "Port"
    )
    game.rewind("pier", t["revision"])
    assert read(game)["gear"] == s["gear"]


def test_appointment_before_shift_at_same_address(game):
    map_out(game)
    employ(game, schedule="7-15")
    s = step(game, "event today 06:30|Briefing|Tower")
    api = web(game)
    arrived = api.game_act(button(s))
    assert arrived.get("calendar_card") and not arrived.get("shift_card")
    assert arrived["calendar_card"]["варианты"][0]["label"] == "Wait until 06:30"
    on_time = api.game_act(button(arrived))
    assert on_time["minute"] == 30 and not on_time["appointments"]
    work = api.game_act(button(on_time))
    assert work["shift_card"] and work["minute"] == 30


def test_deadline_button_stops_at_the_first_visible_deadline(game):
    first = step(game, "deadline 180|Mail")
    assert "Mail" in first["simulation"]["datebook"]["alert"]
    second = step(game, "deadline 32|Ferry")
    assert "Ferry" in second["simulation"]["datebook"]["alert"]
    packet = button(second)
    api = web(game)
    assert "Ferry" in api.game_state("pier", "Iris")["choice_card"]["вопрос"]
    result = api.game_act(packet)
    assert "Ferry" in result["last"] and result["minute"] == 32
    assert "Mail" in result["simulation"]["datebook"]["alert"]
    with pytest.raises(ValueError):
        api.game_act(packet)


def test_deadline_button_avoids_duplicate_wait_for_same_appointment(game):
    step(game, "deadline 30|Bell")
    s = step(game, "event today 06:30|Tea")
    assert len(s["calendar_card"]["варианты"]) == 1
    assert "Tea" in s["calendar_card"]["вопрос"] and "Bell" in s["calendar_card"]["вопрос"]
    after = web(game).game_act(button(s))
    assert not after["appointments"] and not after["simulation"]["deadlines"]
