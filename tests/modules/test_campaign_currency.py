"""Reprice a provisional economy exactly once when a committed scene reveals its setting."""

import json
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from ely.core.store import Store
from plugins.gm import bank, economy
from plugins.gm.plugin import GameMaster


@contextmanager
def table(tmp_path, reply=None, locale="en"):
    store = Store(tmp_path / "port.db")
    game = GameMaster()
    game.setup(
        SimpleNamespace(
            store=store,
            cfg=SimpleNamespace(locale=locale),
            llm=SimpleNamespace(chat_json=reply) if reply else None,
        )
    )
    try:
        yield game
    finally:
        store.db.close()


def start(game, world="Port", era="modern", premise="A quiet morning."):
    return game.start_blueprint(
        "bay", {"world": world, "era": era, "premise": premise, "hero": "Iris"}
    )


def view(game, hero="Iris"):
    return json.loads(game.actor_state("bay", hero))


def play(game, action, hero="Iris", reject=False):
    old = view(game, hero)
    res = json.loads(game._resolve_turn("bay", action, old["revision"], hero=hero))
    after = view(game, hero)
    if reject:
        assert res.get("error") and after == old
    else:
        assert res.get("revision") == old["revision"] + 1, res.get("error")
    return after


def narrate(game):
    game.gm_mode("bay", "narrated")


def joint(game):
    assert "error" not in json.loads(
        game.gm_create("bay", player="two", name="Kai", role="student")
    )


def test_whole_party_changes_once_across_replays_restart_and_rewind(tmp_path):
    with table(
        tmp_path, lambda *_a, **_k: {"narration": "На улицах Москвы многолюдно."}
    ) as gm:
        first = start(gm, premise="Живу одна.")
        assert first["economy"]["provisional"]
        joint(gm)
        play(gm, "deposit 100")
        play(gm, "bank_loan 500", "Kai")
        play(gm, "purse_in 200")
        narrate(gm)
        before = view(gm)
        other = view(gm, "Kai")
        now = play(gm, "look", "Kai")
        assert now["economy"]["unit"] == "RUB"
        assert not now["economy"].get("provisional")
        assert now["coins"] == other["coins"] * 90
        assert now["debt"] == 45000 and now["simulation"]["account"] == 45000
        assert now["family_cash"] == 18000
        iris = view(gm)
        assert (
            iris["coins"] == before["coins"] * 90
            and iris["simulation"]["account"] == 9000
        )
        assert iris["home"]["weekly"] == before["home"]["weekly"] * 90
        assert iris["home"]["due"] == before["home"]["due"]
        assert iris["payments"][-1]["amount"] == -200
        assert iris["payments"][-1]["unit"] == "USD"
        assert "USD" in gm.panel_view(iris, iris)["banking"]["statement"][0]
        assert (
            json.loads(gm.retry_narration("bay", now["revision"]))["error"] == "stale"
        )
    with table(
        tmp_path, lambda *_a, **_k: {"narration": "London wakes up."}, "ja"
    ) as gm:
        now = play(gm, "look")
        assert now["economy"]["unit"] == "RUB" and now["coins"] == iris["coins"]
        gm.rewind("bay", now["revision"], steps=2)
        s = view(gm)
        assert s["coins"] == before["coins"] and s["economy"]["provisional"]
        assert s["family_cash"] == 200 and view(gm, "Kai")["debt"] == 500
        again = play(gm, "look")
        assert again["economy"]["unit"] == "GBP" and again["family_cash"] == 158


def test_pending_scene_and_untrusted_player_words_never_set_the_rate(tmp_path):
    with table(tmp_path) as gm:
        start(gm)
        play(gm, "travel Moscow")
        assert view(gm)["economy"]["unit"] == "USD"
        narrate(gm)
        pending = play(gm, "look")
        assert pending["scene_retry"]
        assert pending["economy"]["provisional"]
        assert not gm.panel_view(pending, pending)["banking"]["operations"]
    with table(tmp_path, lambda *_a, **_k: {"narration": "東京の駅に着いた。"}) as gm:
        r = json.loads(gm.retry_narration("bay", pending["revision"]))
        assert r["economy"]["unit"] == "JPY" and r["coins"] == pending["coins"] * 150
        assert view(gm)["coins"] == r["coins"]


def test_stale_scene_cannot_reprice_a_newer_world(tmp_path):
    def race(*a, **kw):
        gm.panel_action(
            "bay", view(gm)["revision"], "edit", {"op": "currency", "value": "CNY"}
        )
        return {"narration": "The streets of Tokyo are quiet."}

    with table(tmp_path, race) as gm:
        s = start(gm)
        narrate(gm)
        play_result = json.loads(gm.gm_act("bay", "look", view(gm)["revision"]))
        assert play_result.get("narration_error") == "stale"
        assert view(gm)["economy"]["unit"] == "CNY"
        assert view(gm)["coins"] == s["coins"]


@pytest.mark.parametrize(
    "label",
    [
        "Moscow and Tokyo",
        "Биение, гигиена и вены.",
        "Вена осталась в другом сезоне.",
        "аниме, самурай, кимоно",
        "We are not in London.",
        "Не в Москве.",
        "Москвабад",
        "It costs 500 yen.",
        "パリではない",
        "这里不是北京",
    ],
)
def test_weak_conflicting_and_negative_clues(tmp_path, label):
    with table(tmp_path, lambda *_a, **_k: {"narration": label}) as gm:
        s = start(gm)
        narrate(gm)
        after = play(gm, "look")
        assert after.get("narration") == label
        assert after["economy"]["provisional"] and after["coins"] == s["coins"]


@pytest.mark.parametrize(
    "place,unit",
    [
        ("В Москве зажглись фонари.", "RUB"),
        ("Kyiv", "UAH"),
        ("Astana", "KZT"),
        ("ソウルで朝を迎えた。", "KRW"),
        ("东京的街道。", "JPY"),
        ("北京的胡同。", "CNY"),
        ("India", "INR"),
        ("Bangkok", "THB"),
        ("Ankara", "TRY"),
        ("Dubai", "AED"),
        ("Zürich", "CHF"),
        ("Mexico City", "MXN"),
        ("São Paulo", "BRL"),
        ("London", "GBP"),
        ("Paris", "EUR"),
        ("New York", "USD"),
    ],
)
def test_country_evidence_for_all_units(tmp_path, place, unit):
    with table(tmp_path, lambda *_a, **_k: {"narration": place}) as gm:
        before = start(gm)
        narrate(gm)
        now = play(gm, "look")
        assert now["economy"]["unit"] == unit and not now["economy"].get("provisional")
        assert now["coins"] == int(before["coins"] * economy.RATES[unit])


@pytest.mark.parametrize(
    "world,era,manual",
    [
        ("Port", "future", ""),
        ("Port", "fantasy", ""),
        ("Port", "old", ""),
        ("Port", "modern", "USD"),
        ("Port", "modern", "EUR"),
        ("New York", "modern", ""),
        ("Barter market", "modern", ""),
        ("Kyoto", "modern", ""),
    ],
)
def test_manual_country_and_special_eras_are_stable(tmp_path, world, era, manual):
    with table(tmp_path, lambda *_a, **_k: {"narration": "Seoul is quiet."}) as gm:
        start(gm, world, era)
        if manual:
            gm.panel_action(
                "bay", view(gm)["revision"], "edit", {"op": "currency", "value": manual}
            )
        narrate(gm)
        s = view(gm)
        after = play(gm, "look")
        assert not after["economy"].get("provisional")
        assert s["economy"] == after["economy"] and s["coins"] == after["coins"]


def test_transfers_cannot_mint_cash_or_spend_another_heros_account(tmp_path):
    with table(tmp_path) as gm:
        start(gm)
        joint(gm)
        a, b = view(gm), view(gm, "Kai")
        play(gm, "purse_in 120")
        play(gm, "purse_out 20", "Kai")
        play(gm, "purse_to_bank 60", "Kai")
        play(gm, "bank_to_purse 40", "Kai")
        s = view(gm, "Kai")
        assert s["coins"] == b["coins"] + 20 and s["simulation"]["account"] == 20
        assert s["family_cash"] == 80 and view(gm)["coins"] == a["coins"] - 120
        assert [r["hero"] for r in s["family_transfers"]] == [
            "Iris",
            "Kai",
            "Kai",
            "Kai",
        ]
        for action in (
            "purse_in 9999999",
            "purse_out 81",
            "bank_to_purse 1",
            "purse_to_bank -5",
            "purse_in 0",
        ):
            play(gm, action, reject=True)
        play(gm, "bank_to_purse 21", "Kai", True)
        assert view(gm, "Kai") == s
        gm.rewind("bay", s["revision"], steps=1)
        assert (
            view(gm)["family_cash"] == 40
            and view(gm, "Kai")["simulation"]["account"] == 60
        )


def test_cashbox_works_without_bank_in_old_world_but_not_in_barter(tmp_path):
    with table(tmp_path) as gm:
        start(gm, era="old")
        joint(gm)
        play(gm, "purse_in 15")
        s = play(gm, "purse_out 5", "Kai")
        assert s["family_cash"] == 10
        assert "purse_to_bank" not in s["actions"]
        assert "purse_out" in {
            a["key"] for a in gm.panel_view(s, s)["banking"]["operations"]
        }
        gm.start_blueprint(
            "village", {"world": "Market", "premise": "A barter world", "hero": "Mai"}
        )
        gm.gm_create("village", player="two", name="Chen")
        world = json.loads(gm.gm_state("village"))
        assert not set(bank.FAMILY).intersection(world["actions"])
        assert (
            json.loads(gm.gm_act("village", "purse_in 5", world["revision"]))["error"]
            == "illegal"
        )


@pytest.mark.parametrize("verb,rate", [("bank_loan", 2), ("borrow", 3)])
@pytest.mark.parametrize(
    "city,unit,amount,limit",
    [
        ("New York", "USD", 100000, 500),
        ("London", "GBP", 100000, 400),
        ("Moscow", "RUB", 900000, 45000),
        ("Moscow", "RUB", 4000000, 45000),
        ("Seoul", "KRW", 1000000, 680000),
        ("Tokyo", "JPY", 5000000, 75000),
    ],
)
def test_daily_interest_cap_uses_campaign_currency(tmp_path, city, unit, amount, limit, verb, rate):
    with table(tmp_path) as gm:
        start(gm, world=city)
        joint(gm)
        before = play(gm, f"{verb} {amount}", "Kai")
        assert before["economy"]["unit"] == unit
        play(gm, "wait 24")
        after = view(gm, "Kai")
        fee = min(limit, amount * rate // 100)
        assert after["debt"] == amount + fee
        payment = after["payments"][-1]
        assert (payment["reason"], payment["amount"], payment["unit"]) == ("interest", -fee, unit)
        assert payment["time"] == 1440
        assert view(gm).get("debt", 0) == 0
    with table(tmp_path) as gm:
        assert view(gm, "Kai")["payments"] == after["payments"]
        gm.rewind("bay", after["revision"])
        restored = view(gm, "Kai")
        assert restored["payments"] == before["payments"]
        assert restored["debt"] == amount


def test_repricing_uses_local_interest_limit_without_converting_past_payments(tmp_path):
    with table(tmp_path, lambda *_a, **_k: {"narration": "A quiet night in Tokyo."}) as gm:
        start(gm)
        play(gm, "bank_loan 50000")
        narrate(gm)
        converted = play(gm, "look")
        assert converted["economy"]["unit"] == "JPY"
        assert converted["debt"] == 7500000
        daily = play(gm, "wait 24")
        assert daily["debt"] == 7575000
        assert [(row["unit"], row["amount"]) for row in daily["payments"]] == [
            ("USD", 50000), ("JPY", 30000), ("JPY", -75000),
        ]
