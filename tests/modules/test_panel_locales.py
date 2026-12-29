"""World switches must stay addressable when the interface changes language."""

import json
import re
from types import SimpleNamespace

import pytest

from ely.core.store import Store
from plugins.gm import daily
from plugins.gm.plugin import GameMaster


@pytest.mark.parametrize(
    "locale,work,buy,bank",
    [
        ("en", "Odd job", "Buy a ration", "Banking"),
        ("ru", "Подработка", "Купить паёк", "Банк"),
        ("ja", "単発の仕事", "食料を買う", "銀行"),
        ("zh", "打零工", "购买口粮", "银行"),
    ],
)
def test_labels_do_not_replace_action_or_rule_keys(tmp_path, locale, work, buy, bank):
    game = GameMaster()
    game.setup(
        SimpleNamespace(
            store=Store(tmp_path / "db"), cfg=SimpleNamespace(locale=locale)
        )
    )
    try:
        game.gm_create("port", "Port", "Find the key", "Jo")
        state = json.loads(game.actor_state("port", ""))
        cards = game.panel_view(state, state)
        moves = {row["text"]: row["label"] for row in cards["quick_moves"]}
        assert (moves["work"], moves["buy"]) == (work, buy)
        rules = cards["systems"][0]
        names = {item["name"]: item["label"] for item in rules["items"]}
        assert names.keys() == daily.SYSTEMS.keys()
        assert names["bank"] == bank
        labels = [
            *names.values(),
            rules["title"],
            *moves.values(),
            cards["hero_details"]["wallet"]["line"],
            cards["progress"][0]["имя"],
        ]
        labels.extend(item["label"] for item in cards["hero_details"]["debug"])
        if locale != "ru":
            assert not re.search("[а-яё]", " ".join(labels), re.I)
        game.panel_action("port", 0, "system_toggle", {"name": "bank"})
        changed = json.loads(game.actor_state("port", ""))
        assert changed["disabled"] == ["bank"]
        assert changed["history"][-1]["text"] == bank
        assert "deposit" not in changed["actions"]
        game.panel_action("port", 1, "system_toggle", {"name": "bank"})
        assert "deposit" in json.loads(game.actor_state("port", ""))["actions"]
    finally:
        game.db.close()


def test_live_sheet_switches_locale_without_rewriting_the_campaign(tmp_path):
    database = tmp_path / "campaign.db"
    saved = None
    for locale, clinic, active, item in (
        ("ru", "Клиника", "Активно", "Бинт"),
        ("en", "Clinic", "Active", "Bandage"),
        ("ja", "診療所", "進行中", "包帯"),
        ("zh", "诊所", "进行中", "绷带"),
    ):
        game = GameMaster()
        game.setup(
            SimpleNamespace(store=Store(database), cfg=SimpleNamespace(locale=locale))
        )
        try:
            if saved is None:
                game.gm_create("port", "Port", "Look for a blue boat", "Jo")
                healthy = json.loads(game.gm_state("port"))
                first = game.panel_view(healthy, healthy)["clinic"]
                assert not first["actions"] and not first["hosp"]
                game.panel_action(
                    "port",
                    0,
                    "edit",
                    {
                        "op": "story",
                        "kind": "задание",
                        "value": "Signal|Tower|Visit;Reply",
                    },
                )
                game.gm_act("port", "shop", 1)
                game.gm_act("port", "injury wrist|1", 2)
                saved = game._read("port")
            state = json.loads(game.actor_state("port", "Jo"))
            assert state["revision"] == 3
            cards = game.panel_view(state, state)
            assert cards["journal_status"]["активно"] == active
            assert state["quests"][0]["название"] == "Signal"
            assert state["quests"][0]["статус"] == "активно"
            cl = cards["clinic"]
            assert cl["title"] == clinic
            assert cl["actions"][0]["key"] == "hospital"
            assert [v["key"] for v in cl["hosp"]] == ["admit 1", "admit 2"]
            assert [v["price"] for v in cl["actions"] + cl["hosp"]] == [150, 550, 950]
            shop = game.panel_offers(state)["shop_card"]
            assert shop["item_labels"]["bandage"] == item
            assert {"item": "bandage", "price": "5"} in shop["goods"]
            assert game._read("port") == saved
        finally:
            game.db.close()


@pytest.mark.parametrize(
    "locale,facility,release",
    [
        ("en", "Hospital", "Discharged"),
        ("ru", "Госпиталь", "Выписка"),
        ("ja", "病院", "退院"),
        ("zh", "医院", "出院"),
    ],
)
def test_clinic_bills_the_displayed_price_and_drops_actions_until_discharge(
    tmp_path, locale, facility, release
):
    game = GameMaster()
    game.setup(
        SimpleNamespace(store=Store(tmp_path / "db"), cfg=SimpleNamespace(locale=locale))
    )
    try:
        game.gm_create("port", "Port", "Find the key", "Jo")
        injured = json.loads(game.gm_act("port", "injury wrist|1", 0))
        option = game.panel_view(injured, injured)["clinic"]["hosp"][0]
        cmd = game.panel_command("port", "clinic", {"what": option["key"], "price": 0})
        admitted = json.loads(game.gm_act("port", cmd, 1))
        assert admitted["ward"]["fee"] == option["price"]
        current = game.panel_view(admitted, admitted)["clinic"]
        assert current["status"] == facility
        assert f"{facility} · {option['price']}" in admitted["last"]
        assert admitted["ward"]["place"] == "госпиталь"
        assert not current["actions"] and not current["hosp"]
        assert json.loads(game.gm_act("port", cmd, 1))["error"] == "stale"
        recovered = json.loads(game.gm_act("port", "rest 24", 2))
        assert not game.panel_view(recovered, recovered)["clinic"]["status"]
        assert recovered["hp"] == recovered["max_hp"]
        assert f"{release} · {facility}" in recovered["last"]
        injured = json.loads(game.gm_act("port", "injury wrist|1", 3))
        treated = json.loads(game.gm_act("port", "hospital", 4))
        assert f"{facility} · 150" in treated["last"]
    finally:
        game.db.close()


def test_weather_is_translated_only_in_the_panel(tmp_path):
    from plugins.gm.weather import WEATHER

    for locale in ("ru", "en", "ja", "zh"):
        game = GameMaster()
        game.setup(
            SimpleNamespace(store=Store(tmp_path / locale), cfg=SimpleNamespace(locale=locale))
        )
        try:
            game.gm_create("port", "Port", "Find the key", "Jo")
            state = json.loads(game.actor_state("port", "Jo"))
            for season in WEATHER.values():
                for phrase, _ in season:
                    state["simulation"]["weather"] = phrase
                    view = game.panel_view(state, state)
                    assert view["weather"]
                    assert (view["weather"] == phrase) == (locale == "ru")
                    assert state["simulation"]["weather"] == phrase
            state["simulation"]["weather"] = "Port fog"
            assert game.panel_view(state, state)["weather"] == "Port fog"
        finally:
            game.db.close()
