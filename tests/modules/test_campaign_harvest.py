"""Exercise the party's shared produce ledger across saves and turns."""

import json

import pytest
from test_campaign_broadcast import start
from test_campaign_employment import opened, view
from test_campaign_payers import records


@pytest.mark.parametrize(
    "lang,key,fruit,alias,milk,unit",
    [
        ("en", "Harvest", "fruit", "fruits", "milk", "L"),
        ("ru", "Запасы", "фрукты", "фруктов", "молоко", "л"),
        ("ja", "収穫", "果物", "果物", "牛乳", "リットル"),
        ("zh", "收成", "水果", "水果", "牛奶", "升"),
    ],
)
def test_records_keep_shared_quantities_after_restart(
    tmp_path, lang, key, fruit, alias, milk, unit
):
    with opened(tmp_path, lang) as gm:
        start(gm)
        records(
            gm,
            f"{key}: {fruit} 9\n{key}: {alias} -2\n{key}: {milk} 1,75 {unit}\n{key}: {milk} +0.125",
        )
        totals = {
            "fruit": {"amount": 7, "unit": "pcs"},
            "milk": {"amount": 1.875, "unit": "L"},
        }
        for who in ("Iris", "Kai"):
            state = view(gm, who)
            assert state["harvest"] == totals
            assert fruit in state["harvest_line"] and milk in state["harvest_line"]
            assert "1.875" in state["harvest_line"]
        assert json.loads(gm.gm_story("bay"))["harvest"] == totals
        before = gm._read("bay")
        for bad in [
            "milk +inf",
            "eggs 1e40",
            "fruit 1 junk",
            "unknown +4",
            "milk -1 kg",
            "milk 1.1234",
            "apples --3",
        ]:
            with pytest.raises(ValueError):
                records(gm, "Harvest: honey +1\nHarvest: " + bad)
            assert gm._read("bay") == before
    with opened(tmp_path, lang) as gm:
        assert view(gm)["harvest"] == totals
        records(gm, "Урожай: фруктов -100\nХозяйство: мёд +2 шт")
        assert "fruit" not in view(gm)["harvest"]
        assert view(gm)["harvest"]["honey"]["amount"] == 2
        records(gm, key + ": -")
        assert not view(gm).get("harvest")
        gm.rewind("bay", view(gm)["revision"])
        assert view(gm)["harvest"]["honey"]["amount"] == 2


@pytest.mark.parametrize(
    "lang,prose,negative",
    [
        (
            "ru",
            "Она принесла корзину яблок с участка. Ты собрал 3 яйца. Кай наполнил два ведра молоком. Кай собрал 4,75 л молока.",
            "Маринет принесла фрукты к завтраку. Медведь принёс корзину к крыльцу. Она собрала семена в мешок. Ты не собрал 7 яиц. «Она собрала грибы». Если бы ты собрал 3 яблока!",
        ),
        (
            "en",
            "You brought a basket of apples. You collected 3 eggs. You filled two buckets with milk. You collected 4.75 litres of milk.",
            "You brought fruit to breakfast. You never collected 4 eggs. If you gathered apples it would be enough. You collected 7 eggs? “You picked berries.”",
        ),
        (
            "ja",
            "あなたはりんごを一籠収穫した。卵を3個集めた。牛乳を4.75リットル集めた。",
            "食卓に果物を持ってきた。卵を集めなかった。もしりんごを収穫したら。牛乳を2リットル集めた？「卵を集めた」",
        ),
        (
            "zh",
            "你采摘了一篮苹果。你收集了3个鸡蛋。你收集了4.75升牛奶。",
            "你把水果带到餐桌。你没有收集鸡蛋。如果你采摘了苹果。你收集了牛奶吗？「你采摘了苹果」",
        ),
    ],
)
def test_confirmed_collection_once_per_good(tmp_path, lang, prose, negative):
    from test_campaign_scene_inventory import scene

    with opened(tmp_path, lang) as gm:
        start(gm)
        gm.gm_mode("bay", "narrated")
        scene(gm, negative)
        assert not view(gm).get("harvest")
        outcome = scene(gm, prose + " " + prose)
        assert view(gm)["harvest"] == {
            "apples": {"amount": 1, "unit": "pcs"},
            "eggs": {"amount": 3, "unit": "pcs"},
            "milk": {"amount": 4.75, "unit": "L"},
        }
        assert outcome["narration"].count(gm.lines["harvest"]["gain"] + " · ") == 3
        gm.rewind("bay", outcome["revision"])
        assert not view(gm).get("harvest")


def test_bucket_estimates_and_explicit_measures_do_not_stack(tmp_path):
    from test_campaign_scene_inventory import scene

    with opened(tmp_path) as gm:
        start(gm)
        gm.gm_mode("bay", "narrated")
        scene(
            gm,
            "Она наполнила ведро молоком. Оба ведра полны. Она собрала две корзины грибов.",
        )
        assert view(gm)["harvest"] == {
            "milk": {"amount": 6, "unit": "L"},
            "mushrooms": {"amount": 2, "unit": "pcs"},
        }
        scene(gm, "Ты собрал молоко. Ты собрал яблоки. Варианты: Она собрала пять яиц.")
        assert view(gm)["harvest"]["milk"]["amount"] == 6
        assert view(gm)["harvest"]["apples"]["amount"] == 1
        assert "eggs" not in view(gm)["harvest"]


def test_import_merges_known_forms_and_discards_unrelated_fields(tmp_path):
    from test_campaign_employment import legacy

    from tools.import_campaign import transfer

    pool = {
        "фрукты": {"всего": 2, "ед": "шт", "note": "private"},
        "фруктов": {"всего": 3},
        "молоко": {"всего": 2, "ед": "ведро"},
        "unknown": {"всего": 1},
    }
    src = legacy(tmp_path, [], place="Дом", world={"хозяйство": pool})
    dest = tmp_path / "game.db"
    preview = transfer(src, dest, "p", "bay")
    assert (
        not dest.exists()
        and preview["harvest"] == 2
        and preview["skipped_produce"] == 1
    )
    assert "private" not in str(preview)
    assert transfer(src, dest, "p", "bay", apply=True) == preview | {"applied": True}
    with opened(tmp_path) as gm:
        assert view(gm)["harvest"] == {
            "fruit": {"amount": 5, "unit": "pcs"},
            "milk": {"amount": 6, "unit": "L"},
        }
        assert "private" not in json.dumps(gm._read("bay"))


@pytest.mark.parametrize(
    "entry",
    [
        {"всего": -1},
        {"всего": True},
        {"всего": "nan"},
        {"всего": "99e400"},
        {"всего": 4, "ед": "unknown"},
        None,
    ],
)
def test_import_rejects_invalid_product_measures(tmp_path, entry):
    from test_campaign_employment import legacy

    from tools.import_campaign import transfer

    src = legacy(tmp_path, [], place="Дом", world={"хозяйство": {"яйца": entry}})
    dest = tmp_path / "game.db"
    with pytest.raises(ValueError):
        transfer(src, dest, "p", "bay", apply=True)
    assert not dest.exists()


def test_only_measures_attached_to_produce_count(tmp_path):
    from test_campaign_scene_inventory import scene

    with opened(tmp_path) as gm:
        start(gm)
        gm.gm_mode("bay", "narrated")
        scene(
            gm,
            "You collected 3 eggs at 7. You picked two apples near gate 9. Ты собрала две корзины ягод за 15 минут.",
        )
        assert {k: v["amount"] for k, v in view(gm)["harvest"].items()} == {
            "eggs": 3,
            "apples": 2,
            "berries": 2,
        }
        scene(
            gm,
            "You picked up a picture of mushrooms. You gathered around the fruit stand. Она собрала 20 монет за рыбу. Ты собрал -4 яблока. Ты собрал 2 кг грибов.",
        )
        assert {k: v["amount"] for k, v in view(gm)["harvest"].items()} == {
            "eggs": 3,
            "apples": 2,
            "berries": 2,
        }


@pytest.mark.parametrize(
    "lang,phrase",
    [
        ("en", "You collected two baskets of apples and 4 eggs."),
        ("ru", "Ты собрала две корзины яблок и 4 яйца."),
        ("ja", "りんごを2籠と卵を4個集めた。"),
        ("zh", "你收集了两篮苹果和4个鸡蛋。"),
    ],
)
def test_several_products_in_one_sentence(tmp_path, lang, phrase):
    from test_campaign_scene_inventory import scene

    with opened(tmp_path, lang) as gm:
        start(gm)
        gm.gm_mode("bay", "narrated")
        scene(gm, phrase)
        assert {k: v["amount"] for k, v in view(gm)["harvest"].items()} == {
            "eggs": 4,
            "apples": 2,
        }


def test_harvest_retry_has_one_receipt_and_compact_context(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock

    with opened(tmp_path) as gm:
        start(gm)
        gm.gm_mode("bay", "narrated")
        records(gm, "Harvest: apples 8")
        before = view(gm, "Kai")
        gm.ctx.llm = SimpleNamespace(
            chat_json=Mock(side_effect=[{}, {"narration": "You picked 3 apples."}])
        )
        first = json.loads(
            gm._resolve_turn("bay", "look", before["revision"], hero="Kai")
        )
        assert first["narration_error"] and view(gm)["harvest"]["apples"]["amount"] == 8
        rev = first["revision"]
        result = json.loads(gm.retry_narration("bay", rev))
        assert "apples 3" in result["narration"]
        assert json.loads(gm.retry_narration("bay", rev))["error"] == "stale"
        assert view(gm)["harvest"]["apples"]["amount"] == 11
        story = json.loads(gm.gm_story("bay"))
        story["notes"] = ["x" * 15000]
        monkeypatch.setattr(gm, "gm_story", lambda _: json.dumps(story))
        gm.ctx.llm = SimpleNamespace(
            chat_json=Mock(return_value={"narration": "Dusk fell."})
        )
        gm.gm_narrate("bay")
        payload = json.loads(gm.ctx.llm.chat_json.call_args.args[0][-1]["content"])
        assert payload["harvest"] == {"apples": {"amount": 11, "unit": "pcs"}}


@pytest.mark.parametrize(
    "lang,quote,closing",
    [
        ("ru", "«Ты собрала два яблока", "»"),
        ("en", "“You picked two apples", "”"),
        ("ja", "「りんごを2個", "」"),
        ("zh", "“你收集了两个苹果", "”"),
    ],
)
def test_guide_uses_real_harvest_quantities(tmp_path, lang, quote, closing):
    from pathlib import Path

    from test_campaign_scene_inventory import scene

    manual = (
        Path(__file__).resolve().parents[2]
        / "docs"
        / ("guide" + ("" if lang == "en" else "." + lang) + ".md")
    )
    body = manual.read_text()
    records_block = next(
        x.split("```")[0].strip()
        for x in body.split("```text\n")
        if x.startswith(
            ("Harvest: apples", "Запасы: яблоки", "収穫: りんご", "收成: 苹果")
        )
    )
    phrase = quote[1:] + body.split(quote, 1)[1].split(closing, 1)[0]
    with opened(tmp_path, lang) as gm:
        start(gm)
        records(gm, records_block)
        gm.gm_mode("bay", "narrated")
        assert view(gm)["harvest"]["apples"]["amount"] == 4
        receipt = scene(gm, phrase)
        assert {k: v["amount"] for k, v in view(gm)["harvest"].items()} == {
            "apples": 6,
            "milk": 1.75,
            "eggs": 4,
        }
        gm.rewind("bay", receipt["revision"])
        assert view(gm)["harvest"]["apples"]["amount"] == 4
