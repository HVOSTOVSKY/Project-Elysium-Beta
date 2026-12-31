"""Housing from inventory offers to map travel, storage and weekly settlement."""

import json
from types import SimpleNamespace

import pytest

from ely.core.store import Store
from plugins.gm.plugin import GameMaster


@pytest.fixture
def game(tmp_path):
    store = Store(tmp_path / "homes.db")
    gm = GameMaster()
    gm.setup(SimpleNamespace(store=store))
    gm.gm_create("port", "Port", "Find a boat", "Iris")
    try:
        yield gm
    finally:
        store.db.close()


def state(gm, hero="Iris"):
    return json.loads(gm.actor_state("port", hero))


def book(gm, hero="Iris"):
    s = state(gm, hero)
    return gm.panel_view(s, s)["residence"]


def play(gm, move, hero="Iris"):
    rev = state(gm, hero)["revision"]
    reply = json.loads(gm._resolve_turn("port", move, rev, hero=hero))
    assert reply.get("revision") == rev + 1, (move, reply.get("error"))
    return state(gm, hero)


def choose(gm, section, choice, hero="Iris"):
    cmd = gm.panel_command("port", "home_move", {
        "hero": hero, "section": section, "choice": choice, "cost": 0,
    })
    return play(gm, cmd, hero)


def test_catalog_requotes_and_does_not_offer_unaffordable_rent(game):
    before = state(game)
    groups = book(game)["groups"]
    assert len(groups) == 5 and all(len(group["items"]) == 5 for group in groups)
    assert not any(x["enabled"] for group in groups for x in group["items"])
    for section, choice in [("d0", "c2"), ("d-1", "c0"), ("d0", "c5"), ([], None)]:
        with pytest.raises(ValueError):
            choose(game, section, choice)
    assert state(game) == before
    play(game, "bank_loan 500")
    assert book(game)["groups"][0]["items"][2]["enabled"]
    s = choose(game, "d0", "c2")
    assert s["home"]["weekly"] == 450 and s["simulation"]["account"] == 62
    assert s["coins"] == 0 and s["home"]["due"] == 8
    with pytest.raises(ValueError):
        choose(game, "d0", "c0")
    s = choose(game, "place", "return")
    assert s["location"] == "Дом"
    s = choose(game, "r1", "stash:ration")
    assert s["home"]["rooms"]["Кухня"]["ration"] == 1
    with pytest.raises(ValueError):
        choose(game, "place", "leave")
    s = choose(game, "r1", "take:ration")
    assert s["bag"]["ration"] == 3
    assert not choose(game, "place", "leave").get("home")


def test_phone_in_a_room_is_unavailable_until_retrieved(game):
    game.gm_item("port", "Smartphone", "Iris")
    play(game, "borrow 500|Bo")
    play(game, "rent центр|квартира")
    play(game, "travel Дом")
    s = play(game, "stash Кухня|Smartphone")
    assert not s["phone"]["recv_ok"] and "message" not in s["actions"]
    s = play(game, "take Кухня|Smartphone")
    assert s["phone"]["recv_ok"] and "message" in s["actions"]


def test_custom_home_is_personal_and_owned_home_never_charges_rent(game):
    game.gm_hero("port", "other", "Jo")
    game.panel_action("port", state(game)["revision"], "system_toggle", {"name":"needs"})
    game.panel_action("port", state(game)["revision"], "records", {
        "text": "home: Jo|Cottage|0|Hall|Study",
    })
    assert not state(game).get("home")
    assert state(game, "Jo")["home"]["weekly"] == 0
    choose(game, "place", "return", "Jo")
    assert state(game, "Jo")["location"] == "Cottage"
    game.gm_item("port", "Compass", "Jo")
    choose(game, "r1", "stash:Compass", "Jo")
    with pytest.raises(ValueError):
        choose(game, "r1", "take:Compass", "Iris")
    for _ in range(9):
        play(game, "wait 24")
    other = state(game, "Jo")
    assert not other.get("debt")
    assert other["home"]["rooms"]["Study"] == {"Compass": 1}
    assert not any(row["reason"] == "rent" for row in other.get("payments", []))
    assert other["home"].get("event_at")
    s = choose(game, "r1", "take:Compass", "Jo")
    assert s["bag"]["Compass"] == 1
    game.rewind("port", s["revision"])
    assert state(game, "Jo")["home"]["rooms"]["Study"] == {"Compass": 1}


def test_records_validate_every_field_and_disabled_housing(game):
    s = state(game)
    for raw in ("Jo|Pier|9|Room", "Iris|Pier|-1|Room", "Iris|Pier|5|Room|room",
                "Iris|Pier|50", "Iris|Pier|5|", "Iris|Pier|1|Deck\nhome: Iris|Bay|0|Room"):
        with pytest.raises(ValueError):
            game.panel_action("port", s["revision"], "records", {"text":"home: " + raw})
        assert state(game) == s
    game.panel_action("port", s["revision"], "system_toggle", {"name":"housing"})
    assert not book(game)
    with pytest.raises(ValueError):
        game.panel_action("port", state(game)["revision"], "records", {"text":"home: Iris|Pier|1|Hall"})


def test_capacity_failure_leaves_item_in_room_and_rewind_replays_event(game):
    game.panel_action("port", 0, "records", {"text":"жильё: Iris|Loft|50|Desk"})
    choose(game, "place", "return")
    choose(game, "r0", "stash:ration")
    for _ in range(6):
        game.gm_item("port", "ration", "Iris")
    before = state(game)
    assert before["bag"]["ration"] == 8
    with pytest.raises(ValueError):
        choose(game, "r0", "take:ration")
    assert state(game) == before
    event = play(game, "wait 12")
    assert event["home"]["event_at"] == event["simulation"]["minutes"]
    game.rewind("port", event["revision"])
    again = play(game, "wait 12")
    assert again["last"] == event["last"]


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_housing_catalog_has_no_internal_commands_or_untranslated_class_names(game, lang):
    import tomllib
    from pathlib import Path

    from plugins.gm import housing
    from plugins.gm.campaigns import Party

    with Path(housing.__file__).with_name("voices.toml").open("rb") as stream:
        lines = tomllib.load(stream)[lang]
    actor = Party(state(game))
    card = housing.card(actor, lines)
    assert card["title"] == lines["residence"]["title"]
    assert "_command" not in json.dumps(card)
    assert [group["title"] for group in card["groups"]] == lines["residence"]["districts"]
    for district in card["groups"]:
        assert all(item["title"].startswith(name) for item, name in zip(
            district["items"], lines["residence"]["types"], strict=True
        ))


def add_home(game, address, owner="Iris"):
    game.panel_action("port", state(game)["revision"], "records", {"text": f"home: {owner}|{address}|0|Desk"})


@pytest.mark.parametrize("old", ["Inn · Desk", "Inn · DESK"])
def test_generated_room_does_not_capture_a_known_destination(game, old):
    from plugins.gm import wardrobe

    game.panel_action("port", 0, "edit", {"op": "map_free", "value": False})
    # These exits exist before either address has its own map entry.
    game.gm_place("port", "Port", ways=f"{old}, Inn · 2 · Desk")
    before = state(game)
    add_home(game, "Inn")
    floor = state(game)["home"]["floor"]["Desk"]
    assert floor.casefold() not in {x.casefold() for x in before["map"]["Port"]["exits"]}
    game.gm_place("port", old, ways="Port")
    away = play(game, "travel " + old)
    assert not wardrobe.near(away)
    with pytest.raises(ValueError):
        choose(game, "r0", "stash:ration")
    choose(game, "place", "return")
    entered = choose(game, "r0", "enter")
    assert entered["location"] == floor and wardrobe.near(entered)
    stored = choose(game, "r0", "stash:ration")
    assert stored["home"]["rooms"]["Desk"] == {"ration": 1}
    game.rewind("port", stored["revision"])
    assert state(game)["home"]["rooms"]["Desk"] == {}


def test_moving_out_of_a_room_routes_through_the_former_entrance(game):
    game.panel_action("port", 0, "edit", {"op": "map_free", "value": False})
    add_home(game, "Inn")
    choose(game, "place", "return")
    first = choose(game, "r0", "enter")
    old = first["location"]
    choose(game, "place", "leave")
    add_home(game, "Pines")
    s = state(game)
    assert s["location"] == old and s["map"][old] == first["map"][old]
    assert "Inn" in s["map"]["Pines"]["exits"] and "Pines" in s["map"]["Inn"]["exits"]
    assert old not in s["map"]["Pines"]["exits"]
    assert choose(game, "place", "return")["location"] == "Pines"


def test_shared_entrance_reuses_the_address_but_keeps_each_heros_belongings(game):
    game.gm_hero("port", "other", "Jo")
    game.gm_place("port", "Port", ways="Inn")
    add_home(game, "inn")
    add_home(game, "Inn", "Jo")
    first = state(game)
    assert first["home"]["place"] == "Inn" and "inn" not in first["map"]
    assert first["map"]["Port"]["exits"] == ["Inn"]
    assert first["home"]["floor"] == state(game, "Jo")["home"]["floor"]
    choose(game, "place", "return")
    choose(game, "r0", "stash:ration")
    assert state(game, "Jo")["home"]["rooms"]["Desk"] == {}
    with pytest.raises(ValueError):
        choose(game, "r0", "take:ration", "Jo")
    assert choose(game, "r0", "take:ration")["bag"]["ration"] == 3


def test_second_entrance_cannot_be_a_private_room(game):
    game.gm_hero("port", "other", "Jo")
    add_home(game, "Inn")
    before = state(game)
    with pytest.raises(ValueError):
        add_home(game, before["home"]["floor"]["Desk"], "Jo")
    assert state(game) == before and not state(game, "Jo").get("home")


def test_full_junction_preserves_map_and_money_on_failed_rental(game):
    play(game, "bank_loan 500")
    game.gm_place("port", "Port", ways=", ".join(f"Pier {i}" for i in range(32)))
    before = state(game)
    reply = json.loads(game.gm_act("port", "rent центр|квартира", before["revision"]))
    assert "error" in reply
    assert state(game) == before


def test_shared_room_uses_one_map_address_across_spellings(game):
    game.gm_hero("port", "other", "Jo")
    add_home(game, "Inn")
    game.panel_action("port", state(game)["revision"], "records", {"text": "home: Jo|Inn|0|DESK"})
    first = state(game)
    other = state(game, "Jo")
    assert other["home"]["floor"]["DESK"] == first["home"]["floor"]["Desk"]
    assert first["map"]["Inn"]["exits"] == ["Port", "Inn · Desk"]
    choose(game, "place", "return", "Jo")
    assert choose(game, "r0", "enter", "Jo")["location"] == "Inn · Desk"
    choose(game, "r0", "stash:ration")
    assert state(game, "Jo")["home"]["rooms"]["DESK"] == {}
