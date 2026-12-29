"""Match starting cash and in-game price scaling to the original simulated economy."""

import json
from types import SimpleNamespace

import pytest

from ely.core.store import Store
from plugins.gm.plugin import GameMaster


@pytest.fixture
def gm(tmp_path):
    store = Store(tmp_path / "economy.db")
    gm = GameMaster()
    gm.setup(SimpleNamespace(store=store))
    try:
        yield gm
    finally:
        store.db.close()


def start(gm, place, era="modern", hero="Ari, студентка", premise="Живу одна."):
    s = gm.start_blueprint(
        "bay", {"world": place, "era": era, "hero": hero, "premise": premise}
    )
    assert "error" not in s
    return s


def move(gm, command):
    before = json.loads(gm.gm_state("bay"))
    s = json.loads(gm.gm_act("bay", command, before["revision"]))
    assert s.get("revision") == before["revision"] + 1, s.get("error")
    return s


@pytest.mark.parametrize(
    ("place", "unit", "funds", "rent"),
    [
        ("Сеул", "KRW", 1600000, 400000),
        ("Токио", "JPY", 180000, 45000),
        ("Шанхай", "CNY", 8400, 2100),
        ("Москва", "RUB", 61000, 27000),
        ("Мехико", "MXN", 11000, 5100),
        ("Лондон", "GBP", 1200, 240),
        ("Париж", "EUR", 1200, 280),
        ("Нью-Йорк", "USD", 1500, 300),
        ("Мумбаи", "INR", 37000, 25000),
        ("Цюрих", "CHF", 2000, 270),
        ("Стамбул", "TRY", 19000, 9600),
        ("Дубай", "AED", 6100, 1100),
        ("Киев", "UAH", 22000, 12000),
        ("Алматы", "KZT", 290000, 140000),
        ("Рио-де-Жанейро, Бразилия", "BRL", 3400, 1500),
        ("Бангкок", "THB", 22000, 11000),
        ("東京", "JPY", 180000, 45000),
        ("北京", "CNY", 8400, 2100),
        ("Seoul", "KRW", 1600000, 400000),
        ("上海", "CNY", 8400, 2100),
    ],
)
def test_local_start(gm, place, unit, funds, rent):
    s = start(gm, place)
    assert s["coins"] == funds
    assert s["home"]["weekly"] == rent
    assert s["economy"]["unit"] == unit
    card = gm.panel_view(s, s)
    assert (
        unit in card["residence"]["summary"]
        and str(rent) in card["residence"]["summary"]
    )
    assert unit in card["banking"]["summary"]
    assert s["home"]["due"] == 8


@pytest.mark.parametrize(
    ("place", "era", "role", "expected"),
    [
        ("Inn", "old", "blacksmith", 500),
        ("Ирис", "fantasy", "аристократ", 2400),
        ("Island", "future", "engineer", 6000),
        ("Port", "modern", "CEO", 4500),
        ("Port", "modern", "безработный", 750),
        ("Рынок", "современность", "без гроша", 0),
        ("Town", "modern", "penniless", 0),
        ("Tokyo", "future", "student", 3000),
    ],
)
def test_role_epoch_and_explicit_poverty(gm, place, era, role, expected):
    s = start(gm, place, era, "Ari, " + role, "A quiet day.")
    assert s["coins"] == expected


def test_untyped_world_and_existing_accounts_retain_their_denominations(gm):
    s = json.loads(gm.gm_create("bay", "Pier", "Find a map", "Jo"))
    assert s["coins"] == 12 and not s.get("economy")
    assert move(gm, "work")["coins"] == 15
    assert move(gm, "travel Tokyo")["coins"] == 15
    assert move(gm, "buy")["coins"] == 12


def test_local_prices_are_consistent_and_custom_quotes_stay_literal(gm):
    from plugins.gm import hospital, life, market
    from plugins.gm.campaigns import Party

    s = start(gm, "Tokyo")
    assert move(gm, "work")["coins"] == 180450
    assert move(gm, "buy")["coins"] == 180000
    assert market.prices(Party(s), "Tokyo")["ration"] == 450
    assert life.openings(s)["бариста"]["pay"] == 200000
    assert hospital.price_of(Party(s), 400) == 60000
    move(gm, "leavehome")
    s = json.loads(gm.gm_state("bay"))
    card = gm.panel_view(s, s)["residence"]
    assert "45000" in card["groups"][1]["items"][2]["title"]
    paid = move(gm, "rent спальный|квартира")
    assert paid["coins"] == 135000 and paid["home"]["weekly"] == 45000
    move(gm, "leavehome")
    s = json.loads(gm.gm_state("bay"))
    gm.panel_action(
        "bay", s["revision"], "records", {"text": "home: Ari|Tower|12500|Hall"}
    )
    assert json.loads(gm.gm_state("bay"))["home"]["weekly"] == 12500


def test_secondary_hero_funded_once_does_not_copy_the_first_wallet(gm):
    s = start(gm, "Tokyo", hero="Ari, engineer")
    assert "error" not in json.loads(
        gm.gm_create("bay", player="p2", name="Jo", role="student")
    )
    assert "error" not in json.loads(
        gm.gm_create("bay", player="p2", name="Jo", role="CEO")
    )
    now = json.loads(gm.gm_state("bay"))
    assert now["heroes"]["Jo"]["coins"] == 180000
    assert s["coins"] == now["coins"] == 360000
    after = move(gm, "travel Paris")
    assert after["economy"] == s["economy"] and after["coins"] == 360000


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_player_sees_real_quotes_and_bank_limits(gm, lang):
    gm.setup(SimpleNamespace(store=gm.ctx.store, cfg=SimpleNamespace(locale=lang)))
    s = start(gm, "Tokyo")
    view = gm.panel_view(s, s)
    terms = view["banking"]["terms"]
    assert "10000000" in terms and "30000" in terms
    assert "JPY" in view["hero_details"]["wallet"]["line"]
    for action, delta in (("work", "+450"), ("buy", "-450")):
        result = move(gm, action)
        assert delta in result["last"] and "JPY" in result["last"]
        assert result["payments"][-1]["amount"] == int(delta)
    shop = move(gm, "shop")
    card = gm.panel_offers(shop)["shop_card"]
    assert "JPY" in card["funds_label"] and card["money"] == "180000"
    assert move(gm, "purchase ration")["coins"] == 179550


def test_weekly_rent_stays_in_the_initial_currency(gm):
    s = start(gm, "Seoul")
    assert json.loads(gm.gm_story("bay"))["economy"]["unit"] == "KRW"
    gm.panel_action("bay", s["revision"], "system_toggle", {"name": "needs"})
    for _ in range(7):
        s = move(gm, "wait 24")
    assert s["coins"] == 1200000 and s["home"]["due"] == 15
    assert [r["amount"] for r in s["payments"] if r["reason"] == "rent"] == [-400000]


def test_waiting_for_the_first_character_and_rejoining(gm):
    s = start(gm, "東京", hero="")
    assert s["awaiting_hero"]
    assert "error" not in json.loads(
        gm.gm_create("bay", player="first", name="Iris", role="エンジニア")
    )
    assert move(gm, "buy")["coins"] == 359550
    assert "error" not in json.loads(
        gm.gm_create("bay", player="first", name="Iris", role="CEO")
    )
    assert json.loads(gm.gm_state("bay"))["coins"] == 359550


def test_custom_job_and_store_prices_keep_the_recorded_amount(gm):
    from plugins.gm import life, market
    from plugins.gm.campaigns import Party

    s = start(gm, "東京")
    s["openings"] = {"Lab": {"pay": 11001}}
    assert life.openings(s)["Lab"]["pay"] == 11001
    s["stores"] = {"Pier": {"place": "東京", "hours": "24/7", "prices": {"ration": 71}}}
    assert market.prices(Party(s), "Pier") == {"ration": 71}
