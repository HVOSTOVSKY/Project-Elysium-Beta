"""Russian language checks distinguish technical names from stray English."""

import pytest

from ely.core.language import stray_english


@pytest.mark.parametrize("name", ["Qwen", "Llama", "Ornith", "Pony", "FLUX", "SDXL", "Krea"])
def test_model_names_are_technical_terms(name):
    assert stray_english(f"Модель {name} рисует через ComfyUI, VRAM занята, API отвечает.") == []
    assert stray_english(f"Запускаю {name.lower()}, но memory занята.") == ["memory"]


def test_model_names_do_not_exempt_unrelated_words():
    assert stray_english("Модель Qwen рисует Occasionally и добавляет details.") == [
        "Occasionally", "details"
    ]
    assert stray_english("Модель Qwenish рисует.") == ["Qwenish"]
