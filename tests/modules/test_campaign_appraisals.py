"""Keep appraisals, school marks, sale proceeds and service fees separate."""

import pytest
from test_campaign_broadcast import start
from test_campaign_employment import act, legacy, opened, view
from test_campaign_payers import records
from test_campaign_scene_inventory import scene

LANGS = [
    (
        "en",
        "Appraisal",
        "Sale",
        "Service",
        "You sold the Ring.",
        "Ada paid for the stylist.",
    ),
    ("ru", "Оценка", "Продажа", "Услуга", "Ты продала Ring.", "Ada оплатила стилиста."),
    (
        "ja",
        "査定",
        "売却",
        "サービス",
        "あなたはRingを売った。",
        "Adaがスタイリストの代金を払った。",
    ),
    ("zh", "估价", "出售", "服务", "你卖掉了Ring。", "Ada支付了造型师费用。"),
]


@pytest.mark.parametrize("lang,estimate,sale,service,prose,paid", LANGS)
def test_receipts_and_repeat_after_undo(
    tmp_path, lang, estimate, sale, service, prose, paid
):
    with opened(tmp_path, lang) as gm:
        start(gm)
        gm.gm_item("bay", "Ring", "Kai")
        iris = gm._read("bay")["coins"]
        records(gm, f"{estimate} Kai: ring | 4\n{estimate} Kai: Ring | 9")
        first = gm._read("bay")
        assert first["appraisals"] == {"ring": 9}
        with pytest.raises(ValueError):
            records(gm, f"{sale} Iris: Ring")
        assert first == gm._read("bay")
        records(gm, f"{sale} Kai: Ring\n{service} Kai: Repair | 3 | Dock")
        s = gm._read("bay")
        kai = s["heroes"]["Kai"]
        assert s["coins"] == iris and kai["coins"] == 6
        assert not kai["bag"].get("Ring") and "Repair" not in kai["bag"]
        assert [r["amount"] for r in kai["payments"][-2:]] == [9, -3]
        assert "Repair" in str(s) and "Dock" in str(s)
        gm.rewind("bay", s["turn"])
    with opened(tmp_path, lang) as gm:
        gm.gm_mode("bay", "narrated")
        result = scene(gm, prose + " " + prose)
        assert "+9" in result["narration"]
        assert gm._read("bay")["heroes"]["Kai"]["coins"] == 9
        gm.rewind("bay", result["revision"])
        records(gm, f"{sale} Kai: Ring | 12")
        assert gm._read("bay")["heroes"]["Kai"]["coins"] == 12


def test_grade_has_no_price(tmp_path):
    from test_campaign_education import restore

    restore(tmp_path, [])
    with opened(tmp_path, "ru") as gm:
        records(gm, "оценка Iris: кольцо | 4\nоценка Iris: математика 4")
        assert gm._read("bay")["appraisals"] == {"кольцо": 4}
        assert view(gm)["education"]["grades"] == ["математика: 4"]


@pytest.mark.parametrize(
    "bad",
    [
        "Sale Kai: Ring | 0",
        "Sale Kai: Ring | 7 XYZ",
        "Service Kai: Taxi | -1",
        "Appraisal Kai: ring | 0",
        "Sale Kai: Ring | 10 | 10",
        "Service Kai: Taxi | 2 | Dock | Ada",
        "Sale Kai: лот 1",
        "Service Kai: Taxi | 90",
    ],
)
def test_malformed_receipt_rolls_back(tmp_path, bad):
    with opened(tmp_path) as gm:
        start(gm)
        gm.gm_item("bay", "Ring", "Kai")
        gm.gm_item("bay", "лот 1", "Kai")
        records(gm, "Appraisal Kai: ring | 11\nAppraisal Kai: лот 1 | 6")
        before = gm._read("bay")
        with pytest.raises(ValueError):
            records(gm, "Appraisal Kai: ring | 1\n" + bad)
        assert gm._read("bay") == before


@pytest.mark.parametrize("lang,estimate,sale,service,prose,paid", LANGS)
def test_contact_service_once(tmp_path, lang, estimate, sale, service, prose, paid):
    with opened(tmp_path, lang) as gm:
        start(gm)
        gm.gm_npc("bay", "Ada", card="wallet: 300")
        gm.gm_mode("bay", "narrated")
        before = gm._read("bay")
        reply = scene(gm, paid + " " + paid)
        s = gm._read("bay")
        assert s["npcs"]["Ada"]["wallet"] == 50 and s["npcs"]["Ada"]["spent"] == 250
        assert s["heroes"]["Kai"]["bag"] == before["heroes"]["Kai"]["bag"]
        assert s["heroes"]["Kai"]["coins"] == before["heroes"]["Kai"]["coins"]
        assert reply["narration"].count("-250") == 1
        scene(gm, paid)
        assert gm._read("bay")["npcs"]["Ada"]["wallet"] == 50
        gm.rewind("bay", gm._read("bay")["turn"], steps=2)
        assert gm._read("bay")["npcs"]["Ada"] == before["npcs"]["Ada"]


@pytest.mark.parametrize(
    "text",
    [
        "Ada did not pay for the stylist.",
        "If Ada paid for the stylist.",
        "Ada paid for surgery.",
        "Bo paid for the stylist.",
        "«Ada оплатила стилиста».",
        "Ada paid for the stylist?",
    ],
)
def test_uncertain_service(tmp_path, text):
    with opened(tmp_path) as gm:
        start(gm)
        gm.gm_npc("bay", "Ada", card="wallet: 500")
        gm.gm_mode("bay", "narrated")
        scene(gm, text)
        assert gm._read("bay")["npcs"]["Ada"]["wallet"] == 500


def test_legacy_valuation_and_currency(tmp_path):
    import sqlite3
    from contextlib import closing

    from plugins.gm import currency
    from tools.import_campaign import transfer

    src = legacy(
        tmp_path,
        [],
        world={
            "цены": {"blue   ring": 10, "Private": 98765},
            "валюта": "USD",
            "валюта_по_умолчанию": True,
        },
    )
    with closing(sqlite3.connect(src)) as db, db:
        db.execute("ALTER TABLE gm_heroes ADD COLUMN items TEXT DEFAULT '[]'")
        db.execute("""UPDATE gm_heroes SET items='["Blue Ring"]' WHERE name='Kai'""")
    old = src.read_bytes()
    result = transfer(src, tmp_path / "game.db", "p", "bay", apply=True)
    assert "98765" not in str(result) and src.read_bytes() == old
    with opened(tmp_path) as gm:
        s = gm._read("bay")
        assert s["appraisals"] == {"blue ring": 10}
        currency.settle(s, "We are in Japan.")
        assert s["appraisals"]["blue ring"] == s["heroes"]["Kai"]["coins"] > 10


def test_sell_action_exact_carrier(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        gm.gm_item("bay", "Blue Ring", "Kai")
        records(gm, "Appraisal Kai: blue ring | 9")
        gm.gm_mode("bay", "narrated")
        before = view(gm, "Kai")
        assert "sell" in before["actions"] and "sell" not in view(gm)["actions"]
        assert "9" in gm.item_info(before, "Blue Ring")["sell_label"]
        act(gm, "sell Blue Ring | 90", "Kai", reject=True)
        act(gm, "sell Blue Ring", "Iris", reject=True)
        act(gm, "sell Blue Ring", "Kai")
        assert "sell" not in view(gm, "Kai")["actions"]
        assert gm._read("bay")["heroes"]["Kai"]["coins"] == 9
        gm.rewind("bay", view(gm, "Kai")["revision"])
        assert "sell" in view(gm, "Kai")["actions"]


@pytest.mark.parametrize(
    "text",
    ["Adaがスパ。", "Ada支付了美甲。", "Ada оплатил спа.", "Ada paid for salon."],
)
def test_service_requires_explicit_local_phrase(tmp_path, text):
    with opened(tmp_path) as gm:
        start(gm)
        gm.gm_npc("bay", "Ada", card="wallet: 600")
        gm.gm_mode("bay", "narrated")
        scene(gm, text)
        charged = {
            "Adaがスパ。": 0,
            "Ada支付了美甲。": 120,
            "Ada оплатил спа.": 500,
            "Ada paid for salon.": 200,
        }
        assert gm._read("bay")["npcs"]["Ada"]["wallet"] == 600 - charged[text]


@pytest.mark.parametrize("amount", ["0", "9 XYZ", "1000000001"])
def test_invalid_explicit_amount_never_uses_previous_price(tmp_path, amount):
    with opened(tmp_path) as gm:
        start(gm)
        gm.gm_item("bay", "Pass", "Kai")
        records(gm, "Appraisal Kai: Pass | 7")
        gm.gm_mode("bay", "narrated")
        scene(gm, "You sold the Pass for " + amount + ".")
        kai = gm._read("bay")["heroes"]["Kai"]
        assert kai["bag"].get("Pass") == 1 and not kai["coins"]


def test_only_last_sixty_appraisals_survive(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        for page in range(3):
            records(
                gm,
                "\n".join(
                    f"Appraisal: Item {i} | 2"
                    for i in range(20 * page, 20 * (page + 1))
                ),
            )
        records(gm, "Appraisal: Item 0 | 4\nAppraisal: Item 60 | 3")
        prices = gm._read("bay")["appraisals"]
        assert len(prices) == 60 and "item 1" not in prices and prices["item 0"] == 4
