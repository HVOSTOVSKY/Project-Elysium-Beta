"""A spontaneous drawing uses the prepared prompt without copying it into a second call."""
from plugins.will.plugin import DRAW


def test_drawing_handoff_and_reference():
    instruction = DRAW.format(where="local", quiet=55, notes="", look="portrait reference")
    assert "Автопортрет Элизы" in instruction and "portrait reference" in instruction
    assert "Exclude children" in instruction
    assert instruction.index("image_prompting") < instruction.index("imagine() without arguments")
    assert "pass the finished prompt" not in instruction
