"""Check third-party payment in confirmed turns, card edits and saved games."""

import pytest
from test_campaign_broadcast import start
from test_campaign_employment import act, opened, view
from test_campaign_npc_items import edit
from test_campaign_scene_inventory import scene, store


@pytest.mark.parametrize(
    "lang,field,phrase",
    [
        ("en", "Wallet", "Ada bought you the Atlas for 77."),
        ("ru", "Кошелёк", "Ада купила тебе Atlas за 77."),
        ("ja", "所持金", "アダがあなたにAtlasを77で買った。"),
        ("zh", "钱包", "阿达花了77给你买了Atlas。"),
    ],
)
def test_contact_buys_once_and_undo_restores_wallet(tmp_path, lang, field, phrase):
    payer = {"en": "Ada", "ru": "Ада", "ja": "アダ", "zh": "阿达"}[lang]
    with opened(tmp_path, lang) as gm:
        start(gm)
        store(gm)
        gm.gm_npc("bay", payer)
        edit(gm, "11", name=payer, field=field)
        gm.gm_mode("bay", "narrated")
        old = gm._read("bay")
        assert old["npcs"][payer]["wallet"] == 11
        result = scene(gm, phrase + " " + phrase)
        state = gm._read("bay")
        npc = state["npcs"][payer]
        assert npc["wallet"] == 7 and npc["spent"] == 4
        panel = gm.panel_view(view(gm), view(gm))
        assert field + " · 7" in panel["people"]["npcs"][0]["card"]
        assert panel["edit"]["npcs"][0]["card"]["кошелёк"] == "7"
        assert (
            payer in result["narration"].splitlines()[-1]
            and "-4" in result["narration"]
        )
        assert state["heroes"]["Kai"]["bag"]["Atlas"] == 1
        assert state["coins"] == old["coins"] and not state["bag"].get("Atlas")
        for key in ("payments", "coins"):
            assert state["heroes"]["Kai"].get(key) == old["heroes"]["Kai"].get(key)
    with opened(tmp_path, lang) as gm:
        assert gm._read("bay")["npcs"][payer]["wallet"] == 7
        gm.rewind("bay", result["revision"])
        restored = gm._read("bay")
        assert restored["npcs"][payer] == old["npcs"][payer]
        assert "Atlas" not in restored["heroes"]["Kai"]["bag"]


@pytest.mark.parametrize(
    "lang,phrase",
    [
        ("en", "You bought the Atlas for 9. The family fund paid."),
        ("ru", "Ты купила Atlas за 9, платит семейная касса."),
        ("ja", "あなたは家族の共通資金でAtlasを9で買った。"),
        ("zh", "你用家庭共同资金花了9买了Atlas。"),
    ],
)
def test_only_shared_funds_are_debited(tmp_path, lang, phrase):
    with opened(tmp_path, lang) as gm:
        start(gm)
        store(gm)
        act(gm, "purse_in 7")
        gm.gm_resources("bay", "Kai", money=20)
        gm.gm_mode("bay", "narrated")
        before = gm._read("bay")
        result = scene(gm, phrase)
        state = gm._read("bay")
        assert state["family_cash"] == 3
        row = state["family_transfers"][-1]
        assert (row["hero"], row["amount"], row["reason"]) == ("Kai", -4, "Atlas")
        assert (
            gm.lines["finance"]["family_cash"] in result["narration"].splitlines()[-1]
        )
        assert state["heroes"]["Kai"]["bag"]["Atlas"] == 1
        assert state["heroes"]["Kai"]["coins"] == 20
        assert (
            state["coins"] == before["coins"]
            and state["payments"] == before["payments"]
        )
        gm.rewind("bay", result["revision"])
        assert gm._read("bay")["family_cash"] == 7


@pytest.mark.parametrize("target", ["hero", "contact", "family"])
def test_repeated_narration_keeps_single_property_across_turns(tmp_path, target):
    with opened(tmp_path) as gm:
        start(gm)
        store(gm)
        gm.gm_npc("bay", "Ada", card="wallet: 11")
        act(gm, "purse_in 10")
        gm.gm_resources("bay", "Kai", money=20)
        gm.gm_mode("bay", "narrated")
        phrase = (
            "You bought the Atlas"
            + {
                "hero": ".",
                "contact": ", paid by Ada.",
                "family": ". The family fund paid.",
            }[target]
        )
        scene(gm, phrase)
        first = gm._read("bay")
        assert first["heroes"]["Kai"]["bag"].get("Atlas") == 1
        scene(gm, phrase)
        again = gm._read("bay")
        assert again["heroes"]["Kai"]["bag"] == {"Atlas": 1}
        assert again["heroes"]["Kai"]["coins"] == first["heroes"]["Kai"]["coins"]
        assert again["npcs"]["Ada"]["wallet"] == first["npcs"]["Ada"]["wallet"]
        assert again["family_cash"] == first["family_cash"]


@pytest.mark.parametrize(
    "problem",
    ["unknown", "ambiguous", "remote", "hero", "fund", "wallet", "capacity", "closed"],
)
def test_no_fallback_to_a_hero_or_partial_debit(tmp_path, problem):
    with opened(tmp_path) as gm:
        start(gm)
        store(gm, hours="16-18" if problem == "closed" else "24/7")
        gm.gm_resources("bay", "Kai", money=20)
        if problem == "capacity":
            for i in range(18):
                gm.gm_item("bay", f"Token {i}", "Kai")
        gm.gm_npc(
            "bay",
            "Ada West",
            place="Island" if problem == "remote" else "",
            card="wallet: 0" if problem == "wallet" else "wallet: 100",
        )
        if problem == "ambiguous":
            gm.gm_npc("bay", "Ada East")
        gm.gm_mode("bay", "narrated")
        before = gm._read("bay")
        label = {"unknown": "Ann", "hero": "Iris", "fund": "The family fund"}.get(
            problem, "Ada"
        )
        receipt = scene(gm, f"You bought the Atlas for 20. {label} paid.")
        assert "-4" not in receipt["narration"]
        s = gm._read("bay")
        assert (
            s["npcs"]["Ada West"].get("wallet") == before["npcs"]["Ada West"]["wallet"]
        )
        assert (
            s["heroes"]["Kai"]["coins"] == 20
            and "Atlas" not in s["heroes"]["Kai"]["bag"]
        )
        ledger = before["heroes"]["Kai"]["payments"]
        assert [(row["reason"], row["amount"]) for row in ledger] == [("gm_resources", 20)]
        assert s["heroes"]["Kai"]["payments"] == ledger
        assert s.get("payments") == before.get("payments")
        assert s.get("family_cash") == before.get("family_cash")
        assert s.get("family_transfers") == before.get("family_transfers")
        assert not s["npcs"]["Ada West"].get("spent")


@pytest.mark.parametrize("include", [True, False])
def test_wallet_import_is_opt_in_and_discards_unknown_contacts(tmp_path, include):
    import sqlite3
    from contextlib import closing

    from test_campaign_employment import legacy

    from tools.import_campaign import transfer

    src = legacy(
        tmp_path,
        [],
        world={
            "кошельки": {"Ada": 12345, "Private": 77665},
            "траты_на_меня": {"Ada": 71, "Private": 23456},
        },
    )
    with closing(sqlite3.connect(src)) as db, db:
        db.execute("CREATE TABLE gm_npcs(party_key,name,place,card)")
        db.execute("INSERT INTO gm_npcs VALUES('p','Ada','Dock','{}')")
    old = src.read_bytes()
    dest = tmp_path / "game.db"
    result = transfer(src, dest, "p", "bay", with_characters=include, apply=True)
    assert "12345" not in str(result) and src.read_bytes() == old
    with opened(tmp_path) as gm:
        state = gm._read("bay")
        assert "Private" not in str(state)
        assert state["npcs"]["Ada"].get("wallet") == (12345 if include else None)
        assert state["npcs"]["Ada"].get("spent") == (71 if include else None)


def records(gm, text):
    return gm.panel_action("bay", view(gm)["revision"], "records", {"text": text})


@pytest.mark.parametrize(
    "lang,wallet,buy,payer,paid",
    [
        ("ru", "Кошелёк", "Покупка", "платит", "оплачено"),
        ("en", "Wallet", "Purchase", "payer", "prepaid"),
        ("ja", "所持金", "購入", "支払者", "支払済み"),
        ("zh", "钱包", "购买", "付款人", "已付款"),
    ],
)
def test_explicit_purchase_uses_named_shop_and_payer_in_one_batch(
    tmp_path, lang, wallet, buy, payer, paid
):
    with opened(tmp_path, lang) as gm:
        start(gm)
        store(gm)
        gm.gm_npc("bay", "Ada")
        records(gm, "shop: Pier | 24/7\ngoods: Pier | Atlas | 8")
        records(
            gm,
            f"{wallet} Ada: 6\n{wallet} Ada: +4\n{buy} Kai: Atlas | 77 | Market | {payer} Ada",
        )
        data = gm._read("bay")
        assert data["npcs"]["Ada"]["wallet"] == 6
        assert data["heroes"]["Kai"]["bag"] == {"Atlas": 1}
        assert "-4" in data["last"] and "Ada" in data["last"]
        records(gm, f"{buy} Kai: Atlas | 77 | Market | {payer} Ada")
        records(gm, f"{buy} Kai: Map | 99 | {paid}")
        now = gm._read("bay")
        assert now["heroes"]["Kai"]["bag"] == {"Atlas": 1, "Map": 1}
        assert now["npcs"]["Ada"]["wallet"] == 6 and not now["heroes"]["Kai"].get(
            "payments"
        )
        assert now["heroes"]["Kai"]["purchases"]["Map"] >= 0
        gm.rewind("bay", now["turn"])
        assert gm._read("bay")["heroes"]["Kai"]["bag"] == {"Atlas": 1}


def test_wallet_and_purchase_batch_rolls_back_on_malformed_payer(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        store(gm)
        gm.gm_npc("bay", "Ada")
        before = gm._read("bay")
        with pytest.raises(ValueError):
            records(
                gm,
                "Wallet Ada: 10\nPurchase Kai: Atlas | 4 | Market | payer Ada | payer Iris",
            )
        assert gm._read("bay") == before


def test_wallet_adjustments_are_based_on_recorded_cash_and_spending(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        gm.gm_npc("bay", "Ada")
        records(gm, "Wallet Ada: +9")
        assert gm._read("bay")["npcs"]["Ada"]["wallet"] == 9
        records(gm, "Wallet Ada: 5\nКошелёк Ada: -3 | на тебя")
        current = gm._read("bay")["npcs"]["Ada"]
        assert current["wallet"] == 11 and current["spent"] == 3
        records(gm, "Wallet Ada: -")
        assert "wallet" not in gm._read("bay")["npcs"]["Ada"]


def test_default_wallet_has_a_finite_balance_and_food_can_stack(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        gm.gm_npc("bay", "Ada", who="director")
        records(gm, "shop: Market | 24/7\ngoods: Market | Bread | 3")
        gm.gm_mode("bay", "narrated")
        for copies in (1, 2):
            scene(gm, "Ada bought you the Bread for 6.")
            s = gm._read("bay")
            assert s["npcs"]["Ada"]["wallet"] == 32000 - 3 * copies
            assert s["npcs"]["Ada"]["spent"] == 3 * copies
            assert s["heroes"]["Kai"]["bag"]["Bread"] == copies


def test_barter_rejects_wallet_creation_and_money_records(tmp_path):
    with opened(tmp_path) as gm:
        gm.start_blueprint(
            "bay", {"world": "Market", "premise": "A barter world", "hero": "Iris"}
        )
        gm.gm_npc("bay", "Ada")
        before = gm._read("bay")
        for text in ("Wallet Ada: 22", "Purchase Iris: Map | 5 | payer Ada"):
            with pytest.raises(ValueError):
                records(gm, text)
        with pytest.raises(ValueError):
            edit(gm, "6", name="Ada", field="wallet")
        assert gm._read("bay") == before


def test_zero_wallet_survives_a_repeat_and_next_confirmed_scene(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        gm.gm_npc("bay", "Ada", card="wallet: 4")
        store(gm)
        gm.gm_mode("bay", "narrated")
        scene(gm, "You bought the Atlas for 77. Ada paid for the Atlas.")
        assert gm._read("bay")["npcs"]["Ada"]["wallet"] == 0
        scene(gm, "Ada bought you a Map for 1.")
        s = gm._read("bay")
        assert s["npcs"]["Ada"]["wallet"] == 0 and s["npcs"]["Ada"]["spent"] == 4
        assert s["heroes"]["Kai"]["bag"] == {"Atlas": 1}
