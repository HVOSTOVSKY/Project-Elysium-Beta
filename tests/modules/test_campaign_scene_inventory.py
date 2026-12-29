"""Check ownership and settlement in narrated turns, including retries and rewind."""

import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_campaign_broadcast import start
from test_campaign_employment import opened, view


def scene(gm, prose, who="Kai", *, move="look"):
    gm.ctx.llm = SimpleNamespace(chat_json=Mock(return_value={"narration": prose}))
    current = view(gm, who)
    return json.loads(gm._resolve_turn("bay", move, current["revision"], hero=who))


@pytest.mark.parametrize(
    "lang,phone,coat,prose",
    [
        (
            "ru",
            "телефон",
            "красное пальто",
            "Ты выбросила телефон. С тебя сорвали красное пальто.",
        ),
        (
            "en",
            "Phone",
            "Red coat",
            "Your phone was stolen. You took off the red coat.",
        ),
        (
            "ja",
            "スマホ",
            "赤いコート",
            "あなたはスマホをなくした。あなたは赤いコートを脱いだ。",
        ),
        ("zh", "手机", "红色外套", "你的手机被偷了。你脱下了红色外套。"),
    ],
)
def test_narration_updates_the_correct_bag_and_preserves_a_removed_coat(
    tmp_path, lang, phone, coat, prose
):
    with opened(tmp_path, lang) as gm:
        start(gm)
        for name in ("Kai", "Iris"):
            gm.gm_item("bay", phone, name)
        gm.gm_item("bay", coat, "Kai", slot="back")
        gm.gm_mode("bay", "narrated")
        previous = gm._read("bay")["heroes"]["Kai"]
        assert previous["gear"]["back"] == coat and previous["bag"][phone] == 1
        result = scene(gm, prose)
        current = gm._read("bay")
        kai = current["heroes"]["Kai"]
        assert not kai["bag"].get(phone) and kai["device_lost"]
        assert kai["bag"][coat] == 1 and "back" not in kai["gear"]
        assert current["bag"][phone] == 1 and not current.get("device_lost")
        assert "Kai" in result["narration"] and result["narration"].count("·") >= 2
        assert result["narration"] == current["history"][-1]["text"]
    with opened(tmp_path, lang) as gm:
        assert gm._read("bay")["heroes"]["Kai"] == kai
        gm.rewind("bay", result["revision"])
        back = gm._read("bay")["heroes"]["Kai"]
        assert back["bag"][phone] == 1 and back["gear"]["back"] == coat
        assert not back.get("device_lost")


def store(gm, hours="24/7", price=4):
    gm.panel_action(
        "bay",
        view(gm)["revision"],
        "records",
        {"text": f"shop: Market | {hours}\ngoods: Market | Atlas | {price}"},
    )


@pytest.mark.parametrize(
    "lang,buy,lost,sale",
    [
        (
            "ru",
            "Ты купила Atlas за 77.",
            "У тебя украли Atlas.",
            "Ты продала Atlas за 6.",
        ),
        (
            "en",
            "You bought the Atlas for 77.",
            "You lost the Atlas.",
            "You sold the Atlas for 6.",
        ),
        (
            "ja",
            "あなたはAtlasを77で買った。",
            "あなたはAtlasをなくした。",
            "あなたはAtlasを6で売った。",
        ),
        ("zh", "你花了77买了Atlas。", "你丢了Atlas。", "你以6卖掉了Atlas。"),
    ],
)
def test_shelf_price_protection_and_sale_are_personal_and_reversible(
    tmp_path, lang, buy, lost, sale
):
    with opened(tmp_path, lang) as gm:
        start(gm)
        store(gm)
        gm.gm_resources("bay", "Kai", money=20)
        gm.gm_mode("bay", "narrated")
        before = gm._read("bay")
        coins = before["heroes"]["Kai"]["coins"]
        assert coins >= 4 and before["stores"]["Market"]["prices"] == {"Atlas": 4}
        bought = scene(gm, buy + " " + buy)
        after = gm._read("bay")
        kai = after["heroes"]["Kai"]
        assert kai["bag"].get("Atlas") == 1
        assert kai["coins"] == coins - 4 and kai["payments"][-1]["amount"] == -4
        assert after["coins"] == before["coins"] and not after["bag"].get("Atlas")
        assert "-4" in bought["narration"]
    with opened(tmp_path, lang) as gm:
        kept = scene(gm, lost)
        assert view(gm, "Kai")["bag"]["Atlas"] == 1
        assert "Kai" in kept["narration"]
        sold = scene(gm, sale + " " + sale)
        current = gm._read("bay")["heroes"]["Kai"]
        assert not current["bag"].get("Atlas")
        assert current["coins"] == coins + 2 and current["payments"][-1]["amount"] == 6
        assert "+6" in sold["narration"]
        gm.rewind("bay", sold["revision"])
        restored = gm._read("bay")["heroes"]["Kai"]
        assert restored["coins"] == coins - 4 and restored["bag"]["Atlas"] == 1


@pytest.mark.parametrize(
    "problem,notice",
    [
        ("closed", "Shop closed"),
        ("funds", "Insufficient funds"),
        ("full", "Inventory full"),
        ("missing", "No confirmed price"),
    ],
)
def test_refused_purchase_is_reported_and_never_charged(tmp_path, problem, notice):
    with opened(tmp_path) as gm:
        start(gm)
        store(
            gm,
            "16-18" if problem == "closed" else "24/7",
            10**9 if problem == "funds" else 4,
        )
        gm.gm_resources("bay", "Kai", money=20)
        if problem == "full":
            for i in range(18):
                gm.gm_item("bay", f"Token {i}", "Kai")
        gm.gm_mode("bay", "narrated")
        before = gm._read("bay")["heroes"]["Kai"]
        response = scene(
            gm,
            "You bought the Atlas for 9."
            if problem != "missing"
            else "You bought a kite.",
        )
        after = gm._read("bay")["heroes"]["Kai"]
        assert notice in response["narration"]
        for field in ("payments", "coins", "purchases", "bag"):
            assert before.get(field) == after.get(field)


def test_prose_does_not_spend_from_predictions_dialogue_or_suggestions(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        store(gm)
        gm.gm_resources("bay", "Kai", money=20)
        gm.gm_item("bay", "Map", "Kai")
        gm.gm_mode("bay", "narrated")
        before = gm._read("bay")["heroes"]["Kai"]
        prose = (
            "You lost the Map? You never lost the Map. You nearly lost the Map. "
            "If you bought the Atlas for 7. You will buy the Atlas. Iris lost the Map. "
            "Ada whispered “You sold the Map for 7.” You sold the Map for 0. "
            "Options:\nYou bought the Atlas for 7. You sold the Map for 7."
        )
        response = scene(gm, prose)
        assert "narration" in response
        after = gm._read("bay")["heroes"]["Kai"]
        assert after["bag"] == {"Map": 1}, response["narration"]
        assert after["coins"] == before["coins"] == 20
        assert after["payments"] == before["payments"]


def test_receipt_from_direct_purchase_expires_on_game_clock(tmp_path):
    from test_campaign_employment import act

    with opened(tmp_path) as gm:
        start(gm)
        store(gm)
        gm.gm_resources("bay", "Kai", money=20)
        act(gm, "shop Market", "Kai")
        act(gm, "purchase Atlas", "Kai")
        gm.gm_mode("bay", "narrated")
        scene(gm, "You lost the Atlas.")
        assert view(gm, "Kai")["bag"]["Atlas"] == 1
        gm.gm_mode("bay", "manual")
        act(gm, "wait 24", "Kai")
        gm.gm_mode("bay", "narrated")
        scene(gm, "You lost the Atlas.")
        assert not view(gm, "Kai")["bag"].get("Atlas")


@pytest.mark.parametrize(
    "lang,world,buy,sale",
    [
        (
            "en",
            "Boston",
            "You bought a Brass Lens for 8 USD.",
            "You sold the Brass Lens for 12 USD.",
        ),
        (
            "ru",
            "Москва",
            "Ты купила Brass Lens за 8 рублей.",
            "Ты продала Brass Lens за 12 рублей.",
        ),
        (
            "ja",
            "東京",
            "あなたはBrass Lensを8円で買った。",
            "あなたはBrass Lensを12円で売った。",
        ),
        ("zh", "北京", "你花了8元买了Brass Lens。", "你以12元卖掉了Brass Lens。"),
    ],
)
def test_priced_item_keeps_its_spelling_and_returns_to_the_shelf(
    tmp_path, lang, world, buy, sale
):
    with opened(tmp_path, lang) as gm:
        gm.start_blueprint(
            "bay",
            {
                "world": world,
                "era": "modern",
                "hero": "Iris",
                "premise": "At the pier.",
            },
        )
        gm.panel_action("bay", view(gm)["revision"], "hero_add", {"name": "Kai"})
        assert (
            gm._read("bay")["economy"]["unit"]
            == {"en": "USD", "ru": "RUB", "ja": "JPY", "zh": "CNY"}[lang]
        )
        store(gm)
        gm.gm_resources("bay", "Kai", money=100)
        gm.gm_mode("bay", "narrated")
        original = view(gm, "Kai")["coins"]
        reply = scene(gm, buy)
        after = gm._read("bay")
        assert after["heroes"]["Kai"]["bag"].get("Brass Lens") == 1, (
            reply.get("narration"),
            after.get("economy"),
            after["heroes"]["Kai"]["bag"],
        )
        assert after["stores"]["Market"]["prices"]["Brass Lens"] == 8
        assert view(gm, "Kai")["coins"] == original - 8
        scene(gm, sale)
        assert view(gm, "Kai")["coins"] == original + 4
        assert not view(gm, "Kai")["bag"].get("Brass Lens")


def test_fractional_or_foreign_amount_and_quoted_example_do_not_transfer(tmp_path):
    with opened(tmp_path) as gm:
        start(gm, world="Boston")
        gm.gm_item("bay", "Map", "Kai")
        gm.gm_mode("bay", "narrated")
        before = view(gm, "Kai")
        for line in (
            "You sold the Map for 1.50 USD.",
            "You sold the Map for 5 EUR.",
            "An example. ‘A plan. You sold the Map for 7. The end.’",
        ):
            scene(gm, line)
            assert view(gm, "Kai")["bag"]["Map"] == 1, line
            assert view(gm, "Kai")["coins"] == before["coins"]


def test_shared_storage_loss_requires_the_exact_place_and_explicit_theft(tmp_path):
    from test_campaign_employment import act

    with opened(tmp_path) as gm:
        start(gm)
        gm.gm_item("bay", "Pass", "Iris")
        act(gm, "store Pass")
        here = gm._read("bay")["location"]
        gm.gm_mode("bay", "narrated")
        scene(gm, "You lost the Pass.")
        assert gm._read("bay")["storage"][here] == {"Pass": 1}
        reply = scene(gm, "Someone stole the Pass from storage.")
        assert not gm._read("bay")["storage"][here]
        gm.rewind("bay", reply["revision"])
        assert gm._read("bay")["storage"][here] == {"Pass": 1}


def test_one_receipt_on_retry_and_no_second_settlement(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        store(gm)
        gm.gm_resources("bay", "Kai", money=40)
        gm.gm_mode("bay", "narrated")
        before = view(gm, "Kai")
        gm.ctx.llm = SimpleNamespace(
            chat_json=Mock(side_effect=[{}, {"narration": "You bought the Atlas."}])
        )
        attempt = json.loads(
            gm._resolve_turn("bay", "look", before["revision"], hero="Kai")
        )
        assert (
            attempt["narration_error"] and view(gm, "Kai")["coins"] == before["coins"]
        )
        revision = attempt["revision"]
        response = json.loads(gm.retry_narration("bay", revision))
        assert "Kai" in response["narration"]
        assert json.loads(gm.retry_narration("bay", revision))["error"] == "stale"
        assert view(gm, "Kai")["coins"] == before["coins"] - 4
        assert view(gm, "Kai")["bag"]["Atlas"] == 1


def test_locked_equipment_and_unrelated_speaker_survive(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        gm.gm_item("bay", "Seal", "Kai", slot="neck", cursed=True)
        gm.gm_item("bay", "Pass", "Kai")
        gm.gm_mode("bay", "narrated")
        before = view(gm, "Kai")
        scene(
            gm,
            "You removed the Seal. You sold the Seal for 15. Your Seal was stolen. Ada lost the Pass.",
        )
        after = gm._read("bay")["heroes"]["Kai"]
        assert after["gear"]["neck"] == "Seal" and after["bag"]["Pass"] == 1
        assert after["coins"] == before["coins"]


def test_indefinite_article_does_not_override_recorded_price_or_closed_hours(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        store(gm)
        gm.gm_resources("bay", "Kai", money=100)
        gm.gm_mode("bay", "narrated")
        before = view(gm, "Kai")["coins"]
        scene(gm, "You bought an atlas for 77.")
        assert view(gm, "Kai")["coins"] == before - 4
        assert view(gm, "Kai")["bag"]["Atlas"] == 1
        assert gm._read("bay")["stores"]["Market"]["prices"] == {"Atlas": 4}


def test_narrator_sees_the_selected_purse_and_current_open_shelf_in_a_long_party(
    tmp_path,
):
    with opened(tmp_path) as gm:
        start(gm)
        store(gm)
        gm.panel_action(
            "bay",
            view(gm)["revision"],
            "records",
            {"text": "shop: Remote | 24/7 | Hill\ngoods: Remote | SecretBook | 100"},
        )
        gm.gm_resources("bay", "Kai", money=20)
        gm.gm_item("bay", "Transit pass", "Kai")
        gm.gm_mode("bay", "narrated")
        original = gm.gm_story
        gm.gm_story = lambda key: json.dumps(
            json.loads(original(key)) | {"filler": "z" * 15000}
        )
        scene(gm, "You study the shelf.")
        prompt = str(gm.ctx.llm.chat_json.call_args)
        assert "filler" not in prompt and "SecretBook" not in prompt
        assert "Transit pass" in prompt and "Atlas" in prompt and "Market" in prompt
        assert "spendable" in prompt
