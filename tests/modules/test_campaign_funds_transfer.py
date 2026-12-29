"""Exercise the legacy party ledger through actual turns and reopened profiles."""

import json
import sqlite3
from contextlib import closing, contextmanager
from types import SimpleNamespace

import pytest

from ely.core.store import Store
from plugins.gm import bank
from plugins.gm.campaigns import Party
from plugins.gm.plugin import GameMaster
from tools.import_campaign import transfer


def snapshot(tmp_path, world, *, cash=700, setting="Port"):
    path = tmp_path / "old.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE gm_parties(party_key,setting,story,here,clock,world)")
        db.execute("CREATE TABLE gm_heroes(party_key,name,money)")
        db.execute(
            "INSERT INTO gm_parties VALUES('p',?,'Journey','Dock',?,?)",
            (setting, '{"day":3,"minute":720}', json.dumps(world)),
        )
        db.executemany(
            "INSERT INTO gm_heroes VALUES('p',?,?)", [("Nia", cash), ("Kai", cash)]
        )
    return path


@contextmanager
def opened(dest, locale="en"):
    store = Store(dest)
    try:
        gm = GameMaster()
        gm.setup(SimpleNamespace(store=store, cfg=SimpleNamespace(locale=locale)))
        yield gm
    finally:
        store.db.close()


def state(gm, hero):
    return json.loads(gm.actor_state("bay", hero))


def play(gm, who, action, reject=False):
    old = state(gm, who)
    res = json.loads(gm._resolve_turn("bay", action, old["revision"], hero=who))
    if reject:
        assert res.get("error") and state(gm, who) == old
    else:
        assert res.get("revision") == old["revision"] + 1, res.get("error")
    return state(gm, who)


@pytest.mark.parametrize(
    "symbol,code",
    [
        ("$", "USD"),
        ("€", "EUR"),
        ("£", "GBP"),
        ("₽", "RUB"),
        ("₩", "KRW"),
        ("¥", "JPY"),
        ("₹", "INR"),
        ("₺", "TRY"),
        ("₴", "UAH"),
        ("฿", "THB"),
        ("₸", "KZT"),
        ("CHF", "CHF"),
        ("AED", "AED"),
        ("MX$", "MXN"),
        ("R$", "BRL"),
        ("кр.", "CR"),
        ("монеты", "Cu"),
        ("CNY", "CNY"),
    ],
)
def test_denomination_is_saved_independently_of_location(tmp_path, symbol, code):
    src = snapshot(tmp_path, {"валюта": symbol}, setting="Paris")
    dest = tmp_path / "new.db"
    preview = transfer(src, dest, "p", "bay")
    assert preview["currency"] == code and not dest.exists()
    transfer(src, dest, "p", "bay", apply=True)
    with opened(dest) as gm:
        s = state(gm, "Kai")
        assert s["coins"] == 700
        assert s["economy"]["unit"] == code
        assert bank.available(Party(s)) == (code != "Cu")


@pytest.mark.parametrize("locale", ["ru", "en", "ja", "zh"])
def test_original_prices_spent_wallet_and_new_member(tmp_path, locale):
    src = snapshot(
        tmp_path,
        {"валюта": "¥", "эпоха": "современность", "валюта_задана": True},
        setting="Barter market",
    )
    dest = tmp_path / "new.db"
    with closing(sqlite3.connect(src)) as db, db:
        db.execute("UPDATE gm_heroes SET money=0 WHERE name='Kai'")
        db.execute("CREATE TABLE gm_shops(party_key,name,place)")
        db.execute("CREATE TABLE gm_goods(party_key,shop,item,price)")
        db.execute("INSERT INTO gm_shops VALUES('p','Day','Dock')")
        db.execute("INSERT INTO gm_goods VALUES('p','Day','Tea',9)")
    transfer(src, dest, "p", "bay", apply=True)
    with opened(dest, locale) as gm:
        s = state(gm, "Kai")
        assert not s.get("trades") and s["coins"] == 0
        assert s["stores"]["Day"]["prices"]["Tea"] == 9
        assert play(gm, "Nia", "buy")["coins"] == 250
        assert "error" not in json.loads(
            gm.gm_create("bay", player="new", name="Ari", role="engineer")
        )
        assert state(gm, "Ari")["coins"] == 360000
        assert state(gm, "Kai")["coins"] == 0


def test_shared_loan_paid_by_two_heroes_over_restart_and_undo(tmp_path):
    world = {
        "эпоха": "современность",
        "валюта": "$",
        "долг": 1000,
        "долг_рост": {
            "кредитор": "банк",
            "ставка": 2,
            "день": 1,
            "история": ["Hidden"],
        },
        "банк": {
            "Kai": {"счёт": 500, "карта": "кредитная", "банк": "Hidden"},
            "Else": {"счёт": 900, "карта": "дебетовая"},
        },
    }
    src = snapshot(tmp_path, world)
    original = src.read_bytes()
    dest = tmp_path / "new.db"
    report = transfer(src, dest, "p", "bay", apply=True)
    assert report["shared_debt"] and report["accounts"] == 1
    with opened(dest) as gm:
        s = state(gm, "Kai")
        assert s["ledger"]["банк"]["Kai"]["карта"] == "кредитная"
        assert "Hidden" not in json.dumps(s)
        assert "Else" not in json.dumps(s)
        assert s["debt"] == 1000 and s["loan"]["bank"]
        play(gm, "Nia", "bank_loan 10", True)
        assert play(gm, "Kai", "wait 24")["debt"] == 1020
        assert state(gm, "Nia")["debt"] == 1020
        assert play(gm, "Nia", "repay 200")["coins"] == 500
    with opened(dest, "ja") as gm:
        assert state(gm, "Kai")["debt"] == 820
        paid = play(gm, "Kai", "repay 820")
        assert paid["simulation"]["account"] == 382
        assert not paid.get("loan") and not state(gm, "Nia")["debt"]
        gm.rewind("bay", paid["revision"], steps=1)
        assert state(gm, "Nia")["debt"] == 820
        assert state(gm, "Kai")["simulation"]["account"] == 502
    assert src.read_bytes() == original


@pytest.mark.parametrize("key", ["валюта", "экономика"])
def test_explicit_barter_no_free_offers_or_banking(tmp_path, key):
    src = snapshot(tmp_path, {key: "бартер"}, cash=0, setting="Market")
    dest = tmp_path / "new.db"
    report = transfer(src, dest, "p", "bay", apply=True)
    assert report["currency"] == "barter"
    with opened(dest) as gm:
        s = state(gm, "Kai")
        assert s["economy"]["mode"] == "barter" and not s.get("trades")
        play(gm, "Kai", "buy", True)
        play(gm, "Nia", "bank_loan 20", True)
        play(gm, "Kai", "wait 24")


@pytest.mark.parametrize(
    "world",
    [
        {"валюта": "???"},
        {"эпоха": ["old"]},
        {"долг": True},
        {"долг": -1},
        {"валюта": "бартер"},
        {"экономика": "бартер", "валюта": "$"},
        {"долг": 50, "долг_рост": {"ставка": 11}},
        {"долг": 50, "долг_рост": {"день": 4}},
        {"банк": {"Nia": {"карта": "Unknown", "счёт": 1}}},
    ],
)
def test_inconsistent_ledger_cannot_write_a_partial_campaign(tmp_path, world):
    src = snapshot(tmp_path, world)
    dest = tmp_path / "new.db"
    with pytest.raises(ValueError):
        transfer(src, dest, "p", "bay", apply=True)
    assert not dest.exists()


@pytest.mark.parametrize("actor", ["Kai", "Nia"])
def test_joint_interest_includes_unpaid_rent_once_regardless_of_actor(tmp_path, actor):
    world = {
        "валюта": "$",
        "долг": 1000,
        "долг_рост": {"ставка": 3, "день": 1},
        "жильё": {
            "Kai": {"место": "Dock", "плата": 100, "вид": "аренда", "период аренды": 30}
        },
        "расходы": [
            {
                "система": "жильё",
                "кто": "Kai",
                "сумма": 100,
                "раз в": 30,
                "следующий": 4,
            }
        ],
    }
    src = snapshot(tmp_path, world, cash=0)
    dest = tmp_path / "new.db"
    transfer(src, dest, "p", "bay", apply=True, with_housing=True)
    with opened(dest) as gm:
        play(gm, actor, "wait 24")
        assert state(gm, "Kai")["debt"] == state(gm, "Nia")["debt"] == 1133
        assert state(gm, "Kai")["home"]["due"] == 34


def test_legacy_party_can_take_first_shared_loan_after_import(tmp_path):
    src = snapshot(tmp_path, {"валюта": "₽"})
    dest = tmp_path / "new.db"
    transfer(src, dest, "p", "bay", apply=True)
    with opened(dest) as gm:
        play(gm, "Kai", "bank_loan 500")
        assert state(gm, "Nia")["debt"] == 500
        play(gm, "Nia", "repay 500")
        assert not state(gm, "Kai").get("loan")
        assert state(gm, "Kai")["simulation"]["account"] == 500


@pytest.mark.parametrize(
    "flags,provisional",
    [
        ({}, False),
        ({"валюта_по_умолчанию": True}, True),
        ({"валюта_по_умолчанию": True, "валюта_переведена": True}, False),
        ({"валюта_по_умолчанию": True, "валюта_задана": True}, False),
    ],
)
def test_cashbox_and_currency_flags_survive_import(tmp_path, flags, provisional):
    src = snapshot(tmp_path, {
        "эпоха": "современность", "валюта": "$", **flags,
        "дом": {"касса": 50, "касса_история": ["private history"]},
        "банк": {"Nia": {"счёт": 100, "карта": "дебетовая"}}, "долг": 60,
    })
    original = src.read_bytes()
    dest = tmp_path / "public.db"
    report = transfer(src, dest, "p", "bay", apply=True)
    assert report["family_cashbox"] and report["provisional_currency"] is provisional
    with opened(dest) as gm:
        gm.ctx.llm = SimpleNamespace(chat_json=lambda *_a, **_k: {"narration": "Мы в Москве."})
        gm.gm_mode("bay", "narrated")
        play(gm, "Nia", "look")
    with opened(dest) as gm:
        hero = state(gm, "Nia")
        factor = 90 if provisional else 1
        assert hero["family_cash"] == 50 * factor
        assert hero["simulation"]["account"] == 100 * factor
        assert hero["debt"] == 60 * factor
        assert state(gm, "Kai")["coins"] == 700 * factor
        assert "private history" not in json.dumps(hero)
    assert src.read_bytes() == original


@pytest.mark.parametrize("bad", [-1, True, "10", 1.5])
def test_bad_cashbox_does_not_create_a_profile(tmp_path, bad):
    src = snapshot(tmp_path, {"дом": {"касса": bad}})
    dest = tmp_path / "public.db"
    with pytest.raises(ValueError):
        transfer(src, dest, "p", "bay", apply=True)
    assert not dest.exists()
