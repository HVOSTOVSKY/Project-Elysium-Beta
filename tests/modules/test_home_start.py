"""Home ownership, initial rooms and personal storage in newly assembled stories."""

import json
from types import SimpleNamespace

import pytest

from ely.core.store import Store
from plugins.gm.plugin import GameMaster


@pytest.fixture
def gm(tmp_path):
    store = Store(tmp_path / "story.db")
    game = GameMaster()
    game.setup(SimpleNamespace(store=store))
    try:
        yield game
    finally:
        store.db.close()


def start(gm, world, premise, era="", hero="Iris", **options):
    draft = dict(world=world, premise=premise, era=era, hero=hero, **options)
    s = gm.start_blueprint("bay", draft)
    assert "error" not in s
    return s


def move(gm, action):
    rev = json.loads(gm.gm_state("bay"))["revision"]
    s = json.loads(gm.gm_act("bay", action, rev))
    assert s.get("revision") == rev + 1, s.get("error")
    return s


def test_room_is_home_for_storage_rent_events_and_narration(gm):
    s = start(
        gm,
        "Розовая комната",
        "Популярная стримерша живёт одна в Сибуе.",
        "современность",
    )
    home = s["home"]
    assert home["grade"] == 4 and home["district"] == "центр"
    assert home["weekly"] == 825 and home["due"] == 8
    assert "Розовая комната" in home["rooms"] and s["coins"] == 1500
    assert s["location"] == "Розовая комната"
    card = gm.panel_view(s, s)["residence"]
    assert "825" in card["summary"]
    assert card["groups"][1]["title"] == "Розовая комната"
    s = move(gm, "stash Розовая комната|ration")
    assert s["home"]["rooms"]["Розовая комната"] == {"ration": 1}
    s = move(gm, "wait 13")
    assert s["home"]["event_at"] > home["event_at"]
    plan = json.loads(gm.gm_story("bay"))["home_plan"]
    assert plan["place"] == home["place"] and plan["rooms"][0] == "Розовая комната"
    assert "ration" not in json.dumps(plan)


@pytest.mark.parametrize(
    ("where", "bio", "grade"),
    [
        ("Кофейня", "Живу в собственной квартире в центре.", 3),
        ("Cafe", "I own a suburban cottage.", 3),
        ("駅", "自分のマンションに住んでいる。", 3),
        ("车站", "我住在自己的公寓里。", 3),
        ("Forest", "I inherited a mansion.", 5),
    ],
)
def test_owned_address_is_separate_from_starting_place(gm, where, bio, grade):
    s = start(gm, where, bio, "future", map_free=False)
    home = s["home"]
    assert home["place"] != where and s["location"] == where
    assert home["weekly"] == 0 and home["grade"] == grade
    assert home["place"] in s["map"][where]["exits"]
    cmd = gm.panel_command(
        "bay", "home_move", {"hero": "Iris", "section": "place", "choice": "return"}
    )
    assert move(gm, cmd)["location"] == home["place"]


@pytest.mark.parametrize(
    ("where", "bio", "era"),
    [
        ("На вокзале", "Я в бегах, своей квартиры нет.", "современность"),
        ("Гостиничный номер", "Живу в отеле.", "future"),
        ("Hotel room", "I have no home.", "modern"),
        ("部屋", "住む家がない。", "未来"),
        ("卧室", "我无家可归。", "未来"),
        ("Forest", "Find the lost map.", "fantasy"),
        ("Порт", "Ищу дом для друга.", "старина"),
        ("Площадь", "Герой купил чай и вернулся в город.", ""),
    ],
)
def test_no_invented_address(gm, where, bio, era):
    s = start(gm, where, bio, era)
    assert not s.get("home")
    assert not s.get("map")


def test_pending_hero_uses_personal_backstory_and_does_not_move_the_group(gm):
    s = start(gm, "Порт", "Встретить капитана.", "будущее", hero="")
    assert s["awaiting_hero"] and not s.get("home")
    gm.gm_create(
        "bay", player="p1", name="Iris", backstory="Живу в своём доме в пригороде."
    )
    gm.gm_create("bay", player="p2", name="Kai", backstory="Снимаю однушку в центре.")
    gm.gm_create("bay", player="p3", name="Sam", backstory="В бегах")
    s = json.loads(gm.gm_state("bay"))
    assert s["location"] == "Порт" and s["home"]["district"] == "пригород"
    assert s["home"]["weekly"] == 0 and s["heroes"]["Kai"]["home"]["weekly"] == 210
    assert "home" not in s["heroes"]["Sam"]
    assert s["heroes"]["Kai"]["home"]["place"] != s["home"]["place"]


@pytest.mark.parametrize(
    ("where", "bio"),
    [
        ("Дом культуры", "Концерт начинается через час."),
        ("Родильный дом", "Встречаю подругу."),
        ("Cafe", "Live music starts tonight."),
        ("Площадь", "Я не снимаю квартиру, живу в хостеле."),
        ("Кафе", "Я ищу жильё, у меня нет своей квартиры."),
        ("Port", "I don't own a house and have nowhere to live."),
        ("Office", "I don't live here."),
        ("喫茶店", "住んでいない。"),
        ("舞台", "我不住在公寓里。"),
    ],
)
def test_false_housing_cues(gm, where, bio):
    assert not start(gm, where, bio).get("home")


def test_built_in_room_is_not_duplicated_in_another_language(gm):
    s = start(gm, "Kitchen", "I live here.")
    rooms = json.loads(gm.gm_story("bay"))["home_plan"]["rooms"]
    assert len(rooms) == 4 and rooms.count("Kitchen") == 1
    assert s["home"]["initial_room"] == "Kitchen"


@pytest.mark.parametrize("free", [True, False])
def test_floor_plan_has_real_destinations_and_cannot_create_a_spare_room(gm, free):
    from plugins.gm import hero_habits, wardrobe

    s = start(gm, "Розовая комната", "Живу одна.", map_free=free)
    groups = gm.panel_view(s, s)["residence"]["groups"]
    i = list(s["home"]["rooms"]).index("Кухня")
    key = groups[1 + i]["key"]
    cmd = gm.panel_command(
        "bay", "home_move", {"hero": "Iris", "section": key, "choice": "enter"}
    )
    s = move(gm, cmd)
    assert s["location"] == s["home"]["floor"]["Кухня"]
    assert s["coins"] == 12 and s["minute"] == 1
    assert wardrobe.near(s) and hero_habits.at_home(s, s["location"])
    assert move(gm, "stash Кухня|ration")["bag"]["ration"] == 2
    s = move(gm, "travel Розовая комната")
    s = move(gm, "travel кухня")
    assert s["location"] == s["home"]["floor"]["Кухня"]
    before = gm.gm_state("bay")
    for dest in ("Спальня", "Bedroom", "寝室", "卧室", s["home"]["place"] + " · Attic"):
        assert "error" in json.loads(gm.gm_act("bay", "travel " + dest, s["revision"]))
        assert gm.gm_state("bay") == before
    assert move(gm, "take Кухня|ration")["bag"]["ration"] == 3


def test_home_start_does_not_link_another_players_house_to_a_private_room(gm):
    s = start(gm, "Розовая комната", "Живу одна.", "современность")
    gm.gm_create("bay", player="j", name="Jo", backstory="Живу в квартире.")
    second = json.loads(gm.actor_state("bay", "Jo"))
    assert second["location"] == s["location"]
    assert second["home"]["place"] not in second["map"][s["location"]]["exits"]
    assert second["home"]["place"] != s["home"]["place"]
    assert not set(second["home"]["floor"].values()) & set(s["home"]["floor"].values())


@pytest.mark.parametrize(
    ("where", "bio"),
    [
        ("Площадь", "Снимаю фильм про космос."),
        ("Парк", "Я арендую велосипед."),
        ("Площадь", "Герой собрался купить квартиру в центре."),
        ("Кафе", "Он живой и весь день снимает концерт."),
        ("Cafe", "I rent a car."),
        ("Cafe", "I live in a hostel."),
        ("Задача на сегодня", "Найти карту."),
    ],
)
def test_unrelated_rent_or_purchase_does_not_create_a_lease(gm, where, bio):
    assert not start(gm, where, bio).get("home")


def test_portable_narration_has_an_explicit_plan_without_room_inventory(gm):
    start(gm, "Pink room", "I live alone.", "modern")
    move(gm, "stash Pink room|ration")
    story = json.loads(gm.gm_story("bay"))
    assert "rooms" not in story["simulation"]["home"]
    assert "floor" not in story["simulation"]["home"]
    assert story["home_plan"]["rooms"][0] == "Pink room"
    assert story["simulation"]["home"]["weekly"] == 300
    assert json.loads(gm.gm_state("bay"))["home"]["rooms"]["Pink room"]["ration"] == 1


def test_named_lease_survives_undo_and_is_not_recreated_after_departure(gm):
    s = start(gm, "Pink room", "I live alone.", "modern")
    before = s["home"]
    s = move(gm, "travel Kitchen")
    back = json.loads(gm.rewind("bay", s["revision"]))
    assert back["location"] == "Pink room" and back["home"] == before
    assert not move(gm, "leavehome").get("home")
    assert not move(gm, "look").get("home")
    assert "home_plan" not in json.loads(gm.gm_story("bay"))


@pytest.mark.parametrize("custom", [True, False])
def test_moves_are_available_for_declared_and_rented_floor_plans(gm, custom):
    s = json.loads(gm.gm_create("bay", "Dock", "Find a pilot", "Iris"))
    assert not s.get("home")
    if custom:
        gm.panel_action(
            "bay", 0, "records", {"text": "home: Iris|Lighthouse|0|Study|Workshop"}
        )
        key = "Workshop"
    else:
        move(gm, "borrow 500|Jo")
        move(gm, "rent центр|квартира")
        key = "Кухня"

    def use(section, choice):
        return move(
            gm,
            gm.panel_command(
                "bay",
                "home_move",
                {"hero": "Iris", "section": section, "choice": choice},
            ),
        )

    at = use("place", "return")
    entered = use("r1", "enter")
    assert entered["location"] == entered["home"]["floor"][key]
    assert entered["simulation"]["minutes"] == at["simulation"]["minutes"] + 1
    assert use("r1", "stash:ration")["home"]["rooms"][key]["ration"] == 1
    assert use("r1", "take:ration")["bag"]["ration"] == 3
    assert "home" not in use("place", "leave")


def test_room_walks_do_not_trigger_another_heroes_home_routine(gm):
    from plugins.gm import hero_habits, wardrobe

    s = start(gm, "Kitchen", "I live alone.", "modern")
    gm.gm_create("bay", player="p2", name="Kai", backstory="I live in an apartment.")
    s = move(gm, "travel Room")
    other = json.loads(gm.actor_state("bay", "Kai"))
    assert hero_habits.at_home(s, s["location"])
    assert not hero_habits.at_home(other, s["location"])
    assert wardrobe.near(s)
    assert not wardrobe.near(other)
