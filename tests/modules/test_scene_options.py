"""Keep generated options advisory and save only confirmed game actions."""

import json
from types import SimpleNamespace

import pytest

from ely.core.store import Store
from plugins.gm.plugin import GameMaster


@pytest.fixture
def gm(tmp_path):
    game = GameMaster()
    game.setup(
        SimpleNamespace(
            store=Store(tmp_path / "world.db"), cfg=SimpleNamespace(locale="en")
        )
    )
    game.gm_create("bay", "Island", "Find the map", "Jo")
    try:
        yield game
    finally:
        game.db.close()


@pytest.mark.parametrize(
    "look,edit,keep,remove",
    [
        (
            "Grey eyes. Red hair. Oval face. Tall.",
            "Black hair.",
            "Grey eyes",
            "Red hair",
        ),
        (
            "Серые глаза. Рыжие волосы. Овальное лицо. Высокая.",
            "Чёрные волосы.",
            "Серые глаза",
            "Рыжие волосы",
        ),
        ("緑の瞳。赤い髪。丸顔。長身。", "黒い髪。", "緑の瞳", "赤い髪"),
        ("绿眼睛。红头发。圆脸。高个子。", "黑头发。", "绿眼睛", "红头发"),
    ],
)
def test_partial_appearance_keeps_other_features_and_portrait(
    gm, look, edit, keep, remove
):
    gm.gm_look("bay", "Jo", look)
    gm.gm_look("bay", "Jo", edit)
    gm.gm_look("bay", "Jo", edit)
    updated = json.loads(gm.gm_sheet_show("bay", "Jo"))["look"]
    assert keep in updated and remove not in updated and updated.count(edit[:-1]) == 1
    assert updated in json.loads(gm.gm_portrait("bay", "Jo"))["prompt"]
    gm.gm_look("bay", "Jo", "Dark eyes. Silver hair. Freckles. Long nose.")
    assert keep not in json.loads(gm.gm_sheet_show("bay", "Jo"))["look"]


def test_temporary_details_do_not_overwrite_a_portrait(gm):
    gm.gm_look("bay", "Jo", "Серые глаза. Рыжие волосы. Шрам на щеке. Высокая.")
    gm.gm_look("bay", "Jo", "В синей куртке. Сейчас улыбается.")
    gm.gm_look("bay", "Jo", "В зелёном пальто, голубые глаза.")
    gm.gm_look("bay", "Jo", "Wearing a green jacket. Sitting on a bench.")
    result = json.loads(gm.gm_sheet_show("bay", "Jo"))["look"].casefold()
    assert "рыжие волосы" in result and "голубые глаза" in result
    assert not any(
        x in result
        for x in ("серые", "куртке", "улыбается", "пальто", "jacket", "bench")
    )


@pytest.mark.parametrize("header", ["**Варианты:**", "Options:", "選択肢：", "选项："])
def test_old_narrator_can_offer_choices_without_hiding_the_epilogue(gm, header):
    result = {
        "narration": f"Свет погас.\n{header} сказать ему: «медленнее — швы» | «Стой!» | ждать\nТихо."
    }
    gm.ctx.llm = SimpleNamespace(chat_json=lambda *a, **k: result)
    scene = json.loads(gm.gm_narrate("bay"))
    assert scene["choices"] == ["сказать ему: «медленнее — швы»", "Стой!", "ждать"]
    assert scene["narration"].split() == ["Свет", "погас.", "Тихо."]


def test_choice_validation_does_not_execute_actions(gm):
    result = {
        "narration": "A bell rings.",
        "choices": [
            "wait 15 min",
            "wait 15 min",
            "/stop",
            "  ",
            "look\nfinish",
            "go to the pier",
        ],
    }
    gm.ctx.llm = SimpleNamespace(chat_json=lambda *a, **k: result)
    info = json.loads(gm.gm_narrate("bay"))
    assert info["choices"] == ["wait 15 min", "go to the pier"]
    assert json.loads(gm.gm_state("bay"))["turn"] == 0
    result["hp"] = 300
    assert "error" in json.loads(gm.gm_narrate("bay"))


@pytest.mark.parametrize("heading", ["**Варианты:**", "Options:", "選択肢：", "选项："])
def test_multiline_choices_are_not_legal_events(gm, heading):
    text = f"Quiet pier.\n{heading}\n1. You stole a compass.\n2. Wait\nThe bell rings."
    gm.ctx.llm = SimpleNamespace(chat_json=lambda *a, **k: {"narration": text})
    result = json.loads(gm.gm_narrate("bay"))
    assert result["choices"] == ["You stole a compass.", "Wait"]
    assert result["narration"].split() == ["Quiet", "pier.", "The", "bell", "rings."]
