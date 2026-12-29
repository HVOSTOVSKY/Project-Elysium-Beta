"""Moneyless campaigns, finite offers, player identity and atomic inventory transfers."""

import json
from types import SimpleNamespace

import pytest

from ely.core.store import Store
from plugins.gm import roads
from plugins.gm.campaigns import Party
from plugins.gm.plugin import GameMaster


@pytest.fixture
def game(tmp_path):
    store = Store(tmp_path / "barter.db")
    gm = GameMaster()
    gm.setup(SimpleNamespace(store=store))
    try:
        yield gm
    finally:
        store.db.close()


def start(gm, premise="A barter economy.", world="Harbor", hero="Iris"):
    s = gm.start_blueprint(
        "bay", {"world": world, "era": "modern", "premise": premise, "hero": hero}
    )
    assert "error" not in s
    return s


def state(gm, who="Iris"):
    return json.loads(gm.actor_state("bay", who))


def play(gm, action, who="Iris", reject=False):
    before = state(gm, who)
    result = json.loads(gm._resolve_turn("bay", action, before["revision"], hero=who))
    if reject:
        assert "error" in result and state(gm, who) == before
    else:
        assert result.get("revision") == before["revision"] + 1, result.get("error")
    return state(gm, who)


def record(gm, text):
    return gm.panel_action("bay", state(gm)["revision"], "records", {"text": text})


def offer(gm, who="Iris", index=0):
    s = state(gm, who)
    card = gm.panel_offers(s)["choice_card"]
    assert card["герой"] == who
    return {"hero": who, "tag": card["tag"], "index": index}


@pytest.mark.parametrize(
    "premise",
    [
        "Племя, обмен вещь за вещь, без денег.",
        "В городе натуральный обмен.",
        "Общество без денег.",
        "В поселке только бартер.",
        "The village uses barter.",
        "A world without money.",
        "この村では物々交換で暮らす。",
        "这里的村民以物易物。",
        "世界里没有货币。",
    ],
)
def test_new_story_without_money(game, premise):
    s = start(game, premise, "Tokyo")
    assert s["coins"] == 0 and s["economy"]["mode"] == "barter"
    assert "unit" not in s["economy"]
    assert not s.get("home") or s["home"]["weekly"] == 0
    assert "exchange" in s["actions"]
    assert not {
        "work",
        "steal",
        "buy",
        "shop",
        "purchase",
        "borrow",
        "repay",
        "rent",
        "deposit",
        "withdraw",
        "bank_loan",
        "hire",
        "shift",
        "jobhunt",
    } & set(s["actions"])
    panel = game.panel_view(s, s)
    assert not panel["banking"] and not panel["hero_details"]["wallet"]["line"]
    assert json.loads(game.gm_story("bay"))["economy"]["mode"] == "barter"


@pytest.mark.parametrize(
    "premise",
    [
        "I have no money.",
        "Я осталась без денег.",
        "We no longer barter.",
        "Бартер запрещён.",
        "物々交換はしない。",
        "不再以物易物。",
        "Встреча племянника у реки.",
    ],
)
def test_personal_poverty_negation_and_relatives_are_not_settings(game, premise):
    s = start(game, premise, hero="Iris, penniless")
    assert s["coins"] == 0 and "exchange" not in s["actions"]
    assert play(game, "work")["coins"] == 3


@pytest.mark.parametrize(
    "action",
    [
        "buy",
        "borrow 1",
        "work",
        "steal Jo",
        "shop",
        "purchase ration",
        "bank_loan 10",
        "rent центр|квартира",
        "jobhunt",
        "exchange 99",
    ],
)
def test_reject_money_actions_without_spending_a_turn(game, action):
    start(game)
    play(game, action, reject=True)


@pytest.mark.parametrize(
    "line",
    [
        "shop: A|24/7",
        "vacancy: lab|Pier|24/7|120",
        "home: Iris|Room|9|Bed",
        "barter: ration|ration|1",
        "barter: ration|water|0",
        "barter: water|herb|-1",
    ],
)
def test_bad_record_rolls_back_the_whole_edit(game, line):
    start(game)
    before = state(game)
    with pytest.raises(ValueError):
        record(game, "fact: never commit\n" + line)
    assert state(game) == before


def test_finite_local_stock_cannot_be_bought_twice_and_rewinds(game):
    start(game)
    record(game, "barter: ration|herb|1")
    card = offer(game)
    cmd = game.panel_command("bay", "choice_card", card)
    old = state(game)
    s = play(game, cmd)
    assert s["bag"]["herb"] == 1 and s["bag"]["ration"] == 2
    assert s["coins"] == 0 and not s.get("payments")
    assert "choice_card" not in game.panel_offers(s)
    with pytest.raises(ValueError):
        game.panel_command("bay", "choice_card", card)
    play(game, cmd, reject=True)
    restored = json.loads(game.rewind("bay", s["revision"]))
    assert restored["bag"] == old["bag"] and restored["trades"] == old["trades"]
    assert offer(game)["tag"] != card["tag"]
    play(game, "travel Mountain")
    assert "choice_card" not in game.panel_offers(state(game))
    play(game, cmd, reject=True)


def test_wrong_actor_invalid_index_and_missing_inputs(game):
    start(game)
    game.gm_create("bay", player="p2", name="Kai", role="CEO")
    assert state(game, "Kai")["coins"] == 0
    record(game, "обмен: ration|water|2")
    card = offer(game)
    for bad in (
        {"hero": "Kai"},
        {"index": True},
        {"index": -1},
        {"tag": "job-0"},
        {"hero": ""},
    ):
        with pytest.raises(ValueError):
            game.panel_command("bay", "choice_card", card | bad)
    cmd = game.panel_command("bay", "choice_card", card)
    play(game, cmd, "Kai", reject=True)
    play(game, cmd)
    assert state(game, "Iris")["bag"]["water"] == 1 and not state(game, "Kai")["bag"]
    with pytest.raises(ValueError):
        game.gm_resources("bay", "Iris", money=1)
    with pytest.raises(ValueError):
        game.panel_action(
            "bay",
            state(game)["revision"],
            "edit",
            {"op": "money", "hero": "Iris", "value": 20},
        )


def test_direct_exchange_is_atomic_and_validates_capacity(game):
    start(game)
    record(game, "обмен Iris: ration → нож")
    before = state(game)
    assert before["bag"]["нож"] == 1 and before["bag"]["ration"] == 2
    for raw in [
        "обмен Iris: ра → нож",
        "exchange Iris: ration → water\nexchange Iris: stone → herb",
        "exchange Iris: ration → ration",
    ]:
        with pytest.raises(ValueError):
            record(game, raw)
        assert state(game) == before
    game.gm_resources("bay", "Iris", mana=0)
    from plugins.gm import barter

    before["bag"]["нож"] = 8
    with pytest.raises(ValueError):
        barter.swap(before, before, "ration", "нож")
    assert before["bag"]["ration"] == 2 and before["bag"]["нож"] == 8


def test_care_and_walk_remain_available_without_debt(game):
    s = start(game)
    offers = roads.estimate(Party(s), "City", ["City"], 45, game.lines)
    assert set(offers) == {"walk"}
    s = play(game, "injury Arm|1")
    card = game.panel_view(s, s)["clinic"]
    assert card["actions"][0]["price"] == 0 and card["actions"][0]["debt"] == 0
    s = play(game, "hospital")
    assert s["hp"] == s["max_hp"] and not s.get("debt") and not s.get("payments")


def test_waiting_for_character_and_moneyless_home(game):
    s = start(game, "Barter only. I live alone.", hero="")
    assert s["awaiting_hero"] and s["coins"] == 0
    game.gm_create(
        "bay", player="one", name="Iris", role="student", backstory="I live alone."
    )
    s = state(game)
    assert s["home"]["weekly"] == 0 and s["coins"] == 0
    assert game.panel_view(s, s)["residence"]["groups"]


def test_explicit_barter_in_direct_create_and_late_join(game):
    s = json.loads(game.gm_create("bay", "Рынок", "Мир без денег", "Iris"))
    assert s["coins"] == 0 and "exchange" in s["actions"]
    game.gm_hero("bay", "two", "Jo", role="engineer")
    assert state(game, "Jo")["coins"] == 0
    with pytest.raises(ValueError):
        game.panel_action(
            "bay", state(game)["revision"], "edit", {"op": "currency", "value": "$"}
        )


def test_hero_tool_funds_a_new_sheet_only_once(game):
    start(game, "I live alone.", world="Tokyo", hero="")
    game.gm_hero("bay", "one", "Iris", "engineer")
    game.gm_hero("bay", "two", "Jo", "student")
    assert state(game)["coins"] == 360000
    assert play(game, "buy", "Jo")["coins"] == 179550
    game.gm_hero("bay", "two", "Jo", "CEO")
    assert state(game, "Jo")["coins"] == 179550


def test_negative_vote_does_not_create_a_market(game):
    s = start(game, "No barter. We use cash.", "Market")
    assert "trades" not in s and "exchange" not in s["actions"]


def test_repeated_join_is_read_only_and_never_grants_another_hero(game):
    start(game)
    game.gm_create("bay", player="One", name="Jo", role="Healer")
    before = state(game, "Jo")
    same = json.loads(game.gm_create("bay", player="one", name="Jo", role="CEO"))
    assert same["result"]["role"] == "Healer" and same["revision"] == before["revision"]
    assert json.loads(game.gm_create("bay", player="Two", name="Jo")) == {
        "error": "exists"
    }
    assert state(game, "Jo") == before


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_local_display_names_reach_the_same_inventory_keys(game, lang):
    game.setup(SimpleNamespace(store=game.ctx.store, cfg=SimpleNamespace(locale=lang)))
    start(game)
    labels = game.lines["panel"]
    goods = labels["goods"]
    record(game, f"exchange Iris: {goods['ration']} → {goods['water']}")
    assert state(game)["bag"]["water"] == 1
    record(game, f"barter: {goods['ration']}|{goods['herb']}|2")
    row = game.panel_offers(state(game))["choice_card"]["варианты"][0]
    assert labels["barter_stock"].format(count=2) in row["label"]
    assert row["available"]
    play(game, "exchange 0")
    assert state(game)["bag"]["herb"] == 1
