"""Travel to a real workplace and resolve early or imported shift choices."""

import json
from types import SimpleNamespace

import pytest
from test_campaign_employment import act, contract, opened, restore, view
from test_campaign_roads import game as game
from test_campaign_roads import map_out, read, step
from test_shift_episodes import offer, pick

from modules.communications.local_web.game import GameMixin


def web(gm):
    api = GameMixin()
    api.app = SimpleNamespace(
        registry=SimpleNamespace(plugins={"gm": SimpleNamespace(instance=gm)})
    )
    return api


def employ(gm, title="Guard", schedule="8-17", site="Tower"):
    gm.panel_action(
        "pier",
        read(gm)["revision"],
        "records",
        {"text": f"job Iris: {title} | {schedule} | 100 | {site}"},
    )


def select(gm, state, index):
    return gm.panel_command(
        "pier",
        "choice_card",
        {"hero": "Iris", "tag": offer(gm, state)["tag"], "index": index},
    )


@pytest.mark.parametrize(
    "phrase",
    [
        "Еду на работу!",
        "Сесть в машину и поехать в управление",
        "I'm going to work.",
        "出勤します。",
        "我去上班。",
    ],
)
def test_ask_first_and_travel_on_existing_roads(game, phrase):
    map_out(game)
    employ(game)
    before = read(game)
    s = web(game).game_say(
        {"party": "pier", "text": phrase, "revision": before["revision"]}
    )
    assert (
        s["location"] == "Port"
        and s["hour"] == 6
        and s["minute"] == 0
        and not s["rolls"]
    )
    card = offer(game, s)
    assert "Tower" in card["вопрос"] and "Guard" in card["вопрос"]
    assert select(game, s, 0) == "travel Tower|walk"
    assert "13" in card["варианты"][0]["label"]
    arrived = step(game, select(game, s, 0))
    assert arrived["history"][-1]["journey"]["via"] == ["Market"]
    assert arrived["location"] == "Tower" and (arrived["hour"], arrived["minute"]) == (
        6,
        13,
    )
    assert "08:00" in offer(game, arrived)["вопрос"]
    with pytest.raises(ValueError):
        select(game, s, 0)
    first = step(game, select(game, arrived, 1))
    assert (
        first["hour"] == 8
        and first["minute"] == 0
        and "1/3" in offer(game, first)["вопрос"]
    )
    assert before["coins"] == first["coins"]
    second = web(game).game_say(
        {
            "party": "pier",
            "text": "I check the entrance.",
            "revision": first["revision"],
        }
    )
    assert "2/3" in offer(game, second)["вопрос"] and second["hour"] == 11
    assert second["history"][-1]["action"] == "I check the entrance."
    assert step(game, "shift next")["hour"] == 14
    paid = step(game, "shift next")
    assert paid["coins"] == before["coins"] + 100 and paid["hour"] == 17


def test_ticket_confirmed_once_and_undo(game):
    map_out(game)
    employ(game)
    game.panel_action(
        "pier", read(game)["revision"], "edit", {"op": "money", "delta": 2000}
    )
    quote = json.loads(game.gm_places("pier"))["trips"]["Tower"]["fast"]
    before = read(game)
    s = step(game, "shift commute 1")
    assert s["coins"] == before["coins"]
    assert quote["label"] in offer(game, s)["варианты"][1]["label"]
    cmd = select(game, s, 1)
    assert cmd == "travel Tower|fast"
    t = step(game, cmd)
    assert t["coins"] == before["coins"] - quote["cost"] and t["minute"] == 5
    game.rewind("pier", t["revision"])
    again = read(game)
    assert again["coins"] == before["coins"] and again["location"] == "Port"
    with pytest.raises(ValueError):
        select(game, s, 1)
    t = step(game, select(game, again, 0))
    paid = step(game, select(game, t, 0))
    assert paid["hour"] == 17 and paid["coins"] == before["coins"] + 100
    assert not offer(game, paid)


def test_no_unreachable_ride_or_implicit_spending(game):
    employ(game)
    game.panel_action(
        "pier",
        read(game)["revision"],
        "edit",
        {"op": "map_place", "name": "Port", "value": "Port | Pier | "},
    )
    assert "Tower" not in json.loads(game.gm_places("pier"))["routes"]
    before = read(game)
    s = step(game, "shift commute 1")
    assert (
        s["location"] == "Port"
        and s["coins"] == before["coins"]
        and len(offer(game, s)["варианты"]) == 1
    )
    closed = step(game, select(game, s, 0))
    assert not offer(game, closed) and closed["location"] == "Port"
    map_out(game)
    s = step(game, "shift commute 1")
    assert [select(game, s, i) for i in range(len(offer(game, s)["варианты"]))] == [
        "travel Tower|walk",
        "shift cancel",
    ]
    assert step(game, "shift cancel")["coins"] == before["coins"]


@pytest.mark.parametrize(
    "phrase",
    [
        "Не еду на работу",
        "Я сказал «еду на работу»",
        "Еду на работу?",
        "I am not going to work",
        "出勤しません",
        "我不去上班",
        "еду на работу и выхожу",
    ],
)
def test_quotes_and_questions_do_not_open_a_trip(game, phrase):
    employ(game)
    assert not game.local_command(read(game), phrase)


def test_eligible_window_and_second_contract(tmp_path):
    restore(
        tmp_path, [contract("Guard", "12-20"), contract("Cook", "08-17")], minute=299
    )
    with opened(tmp_path) as gm:
        assert not gm.local_command(view(gm), "Иду на смену")
        s = act(gm, "wait 1m")
        assert not offer(gm, s)
        t = json.loads(gm.play("bay", "Иду на смену", s["revision"]))
        assert "Cook" in offer(gm, t)["вопрос"]
        assert act(gm, pick(gm, t, 1))["hour"] == 8


def test_late_route_cannot_arrive_after_shift(game):
    map_out(game)
    employ(game, schedule="06-07")
    step(game, "wait 06:59")
    s = step(game, "shift commute 1")
    assert [select(game, s, i) for i in range(len(offer(game, s)["варианты"]))] == [
        "shift cancel"
    ]
    assert not offer(game, step(game, "wait 1m"))


def legacy_choice(**fields):
    return {
        "карточка_выбора": {
            "вид": "смена",
            "работа": "Porter",
            "герой": "Kai",
            "окно": "1:Porter",
            "id": "unknown private value",
            "вопрос": "unknown private value",
            "варианты": [{"say": "unknown private value"}, {}],
            **fields,
        }
    }


@pytest.mark.parametrize("place", ["Dock", "Elsewhere"])
def test_old_decision_restores_to_owner_and_drops_old_text(tmp_path, place):
    restore(
        tmp_path,
        [contract()],
        other=[contract()],
        minute=450,
        place=place,
        world=legacy_choice(),
    )
    with opened(tmp_path, "ja") as gm:
        s = view(gm, "Kai")
        assert not offer(gm, view(gm)) and "unknown private value" not in json.dumps(s)
        assert "Porter" in offer(gm, s)["вопрос"]
        assert "unknown private value" not in json.dumps(offer(gm, s))
        if place == "Dock":
            assert act(gm, pick(gm, s, 1), "Kai")["hour"] == 8
        else:
            assert "Dock" in offer(gm, s)["вопрос"]
            assert s["location"] == "Elsewhere" and s["coins"] == 10


@pytest.mark.parametrize(
    "bad",
    [
        {"окно": "0:Porter"},
        {"герой": "Sam"},
        {"работа": "Else"},
        {"вид": "other"},
        {"варианты": []},
    ],
)
def test_no_revival_of_unrelated_or_expired_choices(tmp_path, bad):
    restore(
        tmp_path,
        [contract()],
        other=[contract()],
        minute=450,
        world=legacy_choice(**bad),
    )
    with opened(tmp_path) as gm:
        assert not offer(gm, view(gm, "Kai"))
        assert not offer(gm, view(gm))


def test_trip_requires_explicit_revision(game):
    map_out(game)
    employ(game)
    s = step(game, "shift commute 1")
    with pytest.raises(ValueError, match="missing revision"):
        web(game).game_act(
            {
                "party": "pier",
                "hero": "Iris",
                "action": "choice_card",
                "tag": offer(game, s)["tag"],
                "index": 0,
            }
        )
    assert read(game) == s


def test_midnight_and_previous_decision(tmp_path):
    restore(
        tmp_path,
        [contract(when="23-5")],
        day=2,
        minute=60,
        world=legacy_choice(герой="Iris"),
    )
    with opened(tmp_path) as gm:
        s = view(gm)
        assert "23:00" in offer(gm, s)["вопрос"]
        assert act(gm, pick(gm, s, 0))["hour"] == 29


def test_imported_dismissal_is_personal(tmp_path):
    restore(
        tmp_path,
        [contract()],
        other=[contract()],
        minute=490,
        world={"смена_спрошена_карточкой": {"Iris": "1:Porter"}},
    )
    with opened(tmp_path) as gm:
        assert not offer(gm, act(gm, "look"))
        assert "Porter" in offer(gm, act(gm, "look", "Kai"))["вопрос"]


def test_pick_between_contracts_and_compare_arrival_time(game):
    map_out(game)
    employ(game)
    employ(game, "Cook", "7-14", "Market")
    board = offer(game, step(game, "jobhunt"))
    assert [i["title"] for i in board["варианты"] if i["kind"] == "commute_job"] == [
        "Guard",
        "Cook",
    ]
    s = json.loads(game.play("pier", "Еду на работу", read(game)["revision"]))
    card = offer(game, s)
    assert "Cook" in card["вопрос"] and "07:00–14:00" in card["вопрос"]
    assert "06:06" in card["варианты"][0]["label"]
    assert select(game, s, 0) == "travel Market|walk"
    assert step(game, select(game, s, 0))["minute"] == 6


def test_foreign_trip_disappears_after_deadline(tmp_path):
    restore(tmp_path, [contract()], other=[contract()], minute=920, place="Pier")
    with opened(tmp_path) as gm:
        s = act(gm, "shift commute 1", "Kai")
        c = offer(gm, s)
        assert c["герой"] == "Kai"
        with pytest.raises(ValueError):
            gm.panel_command(
                "bay", "choice_card", {"tag": c["tag"], "hero": "Iris", "index": 0}
            )
        act(gm, "wait 16:01")
        assert not offer(gm, view(gm, "Kai"))
        with pytest.raises(ValueError):
            pick(gm, s, 0)
        assert view(gm, "Kai")["coins"] == 10
