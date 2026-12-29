"""Travel estimates, costs and old route data in a persistent campaign."""

import json
from types import SimpleNamespace

import pytest

from ely.conversation import campaign
from ely.core.store import Store
from ely.i18n import LANGUAGES, pack
from plugins.gm.plugin import GameMaster


@pytest.fixture
def game(tmp_path, monkeypatch):
    monkeypatch.setattr("plugins.gm.weather.weather_of", lambda *args: "ясно")
    gm = GameMaster()
    gm.setup(
        SimpleNamespace(
            store=Store(tmp_path / "roads.db"), cfg=SimpleNamespace(locale="en")
        )
    )
    gm.gm_create("pier", "Port", "Find a pilot", "Iris")
    gm.panel_action("pier", 0, "edit", {"op": "map_free", "value": False})
    try:
        yield gm
    finally:
        gm.db.close()


def read(game):
    return json.loads(game.gm_state("pier"))


def step(game, action):
    before = read(game)
    result = json.loads(game.gm_act("pier", action, before["revision"]))
    assert result.get("revision") == before["revision"] + 1, (
        action,
        result.get("error"),
    )
    return result


def map_out(game):
    game.gm_place("pier", "Port", ways="Tower @ 40m, Market @ 6m")
    game.gm_place("pier", "Market", ways="Tower @ 7m, Port")
    game.gm_place("pier", "Tower", ways="City")


def test_routes_choose_fastest_leg_without_spending_a_turn(game):
    map_out(game)
    before = read(game)
    places = json.loads(game.gm_places("pier"))
    assert places["map"]["Port"]["exits"] == ["Tower", "Market"]
    assert places["routes"]["Tower"] == ["Market", "Tower"]
    assert places["routes"]["City"] == ["Market", "Tower", "City"]
    assert places["trips"]["Tower"]["walk"]["minutes"] == 13
    assert read(game) == before
    s = step(game, "travel Market")
    assert s["history"][-1]["elapsed_minutes"] == 6
    assert step(game, "travel Port")["history"][-1]["elapsed_minutes"] == 6


def test_paid_trip_matches_quote_and_rewinds_all_effects(game):
    map_out(game)
    game.panel_action(
        "pier", read(game)["revision"], "edit", {"op": "money", "delta": 2000}
    )
    before = read(game)
    quote = json.loads(game.gm_places("pier"))["trips"]["Tower"]["fast"]
    assert quote["minutes"] == 5 and 400 <= quote["cost"] <= 800
    trip = step(game, "travel Tower|fast")
    assert trip["location"] == "Tower"
    assert trip["hour"] == 6 and trip["minute"] == 5
    assert trip["coins"] == before["coins"] - quote["cost"]
    assert trip["history"][-1]["journey"]["via"] == ["Market"]
    assert "Market" in trip["last"] and "Taxi" in trip["last"]
    assert "Market" not in trip["places"]
    assert (
        json.loads(game.gm_act("pier", "travel Tower|fast", before["revision"]))[
            "error"
        ]
        == "stale"
    )
    game.rewind("pier", trip["revision"])
    for k in ("map", "coins", "minute", "location", "places", "history"):
        assert read(game)[k] == before[k]
    assert read(game)["ledger"].get("дороги") == before["ledger"]["дороги"]


def test_directed_paths_and_rejected_tickets_are_atomic(game):
    map_out(game)
    before = read(game)
    for action in (
        "travel City",
        "travel City|warp",
        "travel Tower|local",
        "travel Port|walk",
        "travel |fast",
        "travel Far|walk",
        "travel City|walk|fast",
    ):
        assert (
            json.loads(game.gm_act("pier", action, before["revision"]))["error"]
            == "illegal"
        )
        assert read(game) == before
    trip = step(game, "travel City|fast")
    assert trip["location"] == "City" and trip["coins"] == before["coins"]
    assert trip["history"][-1]["journey"]["mode"] == "walk"
    assert trip["minute"] == 25
    assert trip["needs"]["усталость"] == 3
    assert (
        json.loads(game.gm_act("pier", "travel Port|walk", trip["revision"]))["error"]
        == "illegal"
    )


def test_rain_night_and_era_adjust_offers_and_clock(game, monkeypatch):
    monkeypatch.setattr("plugins.gm.weather.weather_of", lambda *args: "ливень")
    game.gm_create("hill", "Home", "Find a pilot", "Iris", era="fantasy")
    game.gm_place("hill", "Home", ways="Town @ 50m, Forest @ 30m")
    after = json.loads(game.gm_act("hill", "wait 22:00", 1))
    quotes = json.loads(game.gm_places("hill"))["trips"]
    assert quotes["Town"]["walk"]["minutes"] == 66
    assert quotes["Town"]["fast"]["vehicle"] == "carriage"
    assert quotes["Town"]["fast"]["minutes"] == 22
    assert quotes["Town"]["local"]["vehicle"] == "cart"
    assert quotes["Town"]["local"]["cost"] == 60
    assert set(quotes["Forest"]) == {"walk"}
    trip = json.loads(game.gm_act("hill", "travel Town|walk", after["revision"]))
    assert (trip["hour"], trip["minute"]) == (23, 6)
    assert trip["history"][-1]["elapsed_minutes"] == 66


def test_chat_map_and_editor_keep_times_on_round_trip(game):
    for lang in LANGUAGES:
        labels = pack(lang)["game"]
        campaign(game, "map pier | Port | Dock | Tower @ 40m, Market @ 6m", labels)
        campaign(game, "map pier | Market | Shops | Tower @ 7m", labels)
        result = campaign(game, "route pier Tower", labels)
        assert "Port → Market → Tower" in result and "13" in result and "5" in result
        current = read(game)
        panel = game.panel_view(current, current)
        rows = {row["name"]: row["value"] for row in panel["edit"]["locations"]}
        assert "Market @ 6m" in rows["Port"]
        assert panel["place"]["trips"]["Tower"]["walk"]["label"] in result
        assert read(game) == current


def test_journey_event_is_stable_after_undo_and_reaches_narrator(game, monkeypatch):
    game.gm_place("pier", "Port", ways="Forest A @ 45m, Forest B @ 45m")
    first = step(game, "travel Forest A|walk")
    event = first["history"][-1]["journey"]["event"]
    assert event and event in first["last"]
    data = {}

    def respond(messages, schema, **kwargs):
        data.update(json.loads(messages[-1]["content"]))
        assert "choices" in schema["properties"]
        return {"narration": "At the trail."}

    monkeypatch.setattr(game.ctx, "llm", SimpleNamespace(chat_json=respond), raising=False)
    game.gm_narrate("pier")
    assert data["journey"]["event"] == event
    game.rewind("pier", first["revision"])
    second = step(game, "travel Forest A|walk")
    assert second["history"][-1]["journey"]["event"] == event
    game.rewind("pier", second["revision"])
    assert not step(game, "travel Forest B|walk")["history"][-1]["journey"].get("event")


def test_removing_the_time_in_the_editor_clears_it_for_both_directions(game):
    map_out(game)
    game.panel_action(
        "pier",
        read(game)["revision"],
        "edit",
        {"op": "map_place", "name": "Port", "value": "Port | Tower @ 40m, Market | "},
    )
    assert "market|port" not in read(game)["ledger"]["дороги"]
    assert step(game, "travel Market")["minute"] == 3
    assert step(game, "travel Port")["minute"] == 6


@pytest.mark.parametrize(
    "utterance",
    ["Иду пешком до Tower", "Walk to Tower", "步行到Tower", "Towerまで歩く"],
)
def test_spoken_route_matches_known_destination_in_both_clients(game, utterance):
    from modules.communications.local_web.game import GameMixin

    map_out(game)
    old = read(game)
    web = GameMixin()
    web.app = SimpleNamespace(
        registry=SimpleNamespace(plugins={"gm": SimpleNamespace(instance=game)})
    )
    trip = web.game_say(
        {"party": "pier", "text": utterance, "revision": old["revision"]}
    )
    assert trip["location"] == "Tower" and trip["minute"] == 13
    assert trip["history"][-1]["resolved"] == "travel Tower|walk"
    game.rewind("pier", trip["revision"])
    after = json.loads(game.play("pier", utterance, read(game)["revision"]))
    assert after["location"] == "Tower" and after["minute"] == 13


def test_transport_quotes_do_not_give_permission_to_spend(game):
    map_out(game)
    game.panel_action(
        "pier", read(game)["revision"], "edit", {"op": "money", "delta": 2000}
    )
    old = read(game)
    for message in (
        "Don't take a taxi to Tower",
        "«Еду на такси до Tower»",
        "Take a taxi to Tower if it is cheap",
        "Walk to Nowhere",
    ):
        assert (
            json.loads(game.play("pier", message, old["revision"]))["error"]
            == "offline"
        )
        assert read(game) == old
    trip = json.loads(game.play("pier", "Take a taxi to Tower", old["revision"]))
    assert trip["history"][-1]["journey"]["mode"] == "fast"
    assert trip["payments"][-1]["reason"] == "travel"
    assert trip["coins"] == old["coins"] + trip["payments"][-1]["amount"]


def test_free_exploration_learns_only_walked_links(game):
    game.panel_action(
        "pier", read(game)["revision"], "edit", {"op": "map_free", "value": True}
    )
    before = read(game)
    first = step(game, "travel Dock")
    assert first["ledger"]["дороги"]["dock|port"] == 3
    assert first["map"]["Dock"]["exits"] == ["Port"]
    assert first["map"]["Port"]["exits"] == ["Dock"]
    game.rewind("pier", first["revision"])
    assert read(game).get("map") == before.get("map")
    game.panel_action(
        "pier", read(game)["revision"], "edit", {"op": "money", "delta": 2000}
    )
    after = step(game, "travel Dock|fast")
    assert "dock|port" not in after["ledger"].get("дороги", {})
    assert "Dock" not in after.get("map", {}).get("Port", {}).get("exits", [])


def test_original_walk_estimates_and_legacy_day_three_quotes(game):
    from plugins.gm import roads
    from plugins.gm.campaigns import Party

    state = game._read("pier")
    for src, dest, minutes in [
        ("Покои хозяина замка", "Комната в замке", 2),
        ("Кухня", "Гостиная", 3),
        ("Спальня", "Рынок", 15),
        ("Рынок", "Порт", 12),
        ("Лесная чаща", "Данж", 40),
        ("Спальня", "Логово в лесу", 40),
        ("Дом", "дом", 0),
        ("", "Дом", 0),
    ]:
        assert roads.duration(state, src, dest) == minutes, (src, dest)
    for src, dest, expected in [
        (
            "Квартира",
            "Рынок",
            {"fast": (38, 1700), "local": (70, 60), "walk": (106, 0)},
        ),
        ("Рынок", "Порт", {"walk": (38, 0), "fast": (17, 700)}),
        ("Спальня", "Кухня", {"walk": (2, 0)}),
    ]:
        state.update(location=src, hour=54)
        offers = roads.estimate(Party(state), dest, [dest], None, game.lines)
        assert {k: (v["minutes"], v["cost"]) for k, v in offers.items()} == expected


def test_party_actor_pays_and_debited_once(game):
    map_out(game)
    game.gm_hero("pier", "second", "Kit")
    game.panel_action(
        "pier",
        read(game)["revision"],
        "edit",
        {"op": "money", "hero": "Kit", "delta": 2000},
    )
    before = read(game)
    trip = json.loads(
        game.play("pier", "Take a taxi to Tower", before["revision"], hero="Kit")
    )
    price = trip["history"][-1]["journey"]["cost"]
    assert price > 0 and trip["coins"] == before["coins"]
    assert trip["heroes"]["Kit"]["coins"] == before["heroes"]["Kit"]["coins"] - price
    assert len(trip["heroes"]["Kit"]["payments"]) == 1


def test_weather_is_not_baked_into_a_learned_walk(game, monkeypatch):
    game.panel_action(
        "pier", read(game)["revision"], "edit", {"op": "map_free", "value": True}
    )
    from plugins.gm import roads
    from plugins.gm.campaigns import Party

    dry = roads.estimate(Party(game._read("pier")), "Dock", ["Dock"], None, game.lines)
    monkeypatch.setattr("plugins.gm.weather.weather_of", lambda *args: "ливень")
    outbound = step(game, "travel Dock|walk")
    elapsed = outbound["history"][-1]["elapsed_minutes"]
    assert elapsed == round(dry["walk"]["minutes"] * 1.2)
    assert outbound["ledger"]["дороги"]["dock|port"] == dry["walk"]["minutes"]
    assert step(game, "travel Port|walk")["history"][-1]["elapsed_minutes"] == elapsed


def test_exploration_does_not_shortcut_a_one_way_chain(game):
    game.gm_place("pier", "Port", ways="Market")
    game.gm_place("pier", "Market", ways="Dock")
    game.panel_action(
        "pier", read(game)["revision"], "edit", {"op": "map_free", "value": True}
    )
    step(game, "travel Dock|walk")
    back = step(game, "travel Port|walk")
    assert back["map"]["Port"]["exits"] == ["Market"]
    assert "Port" not in back["map"].get("Dock", {}).get("exits", [])
