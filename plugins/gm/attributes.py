"""Character questionnaire and mapping to the four public attributes."""

TRAIT_BY_WORD = {
    "тело": "тело",
    "сила": "тело",
    "здоровье": "тело",
    "крепость": "тело",
    "ловкость": "ловкость",
    "проворство": "ловкость",
    "скрытность": "ловкость",
    "меткость": "ловкость",
    "ум": "ум",
    "смекалка": "ум",
    "знание": "ум",
    "башка": "ум",
    "дух": "дух",
    "обаяние": "дух",
    "воля": "дух",
    "язык": "дух",
    "харизма": "дух",
}
TRAIT_BY_WORD.update(
    body="тело", agility="ловкость", mind="ум", spirit="дух", нрав="дух"
)


TRAIT_BY_WORD.update({
    "strength": "тело", "dexterity": "ловкость", "intellect": "ум", "charisma": "дух",
    "体力": "тело", "力量": "тело", "敏捷": "ловкость", "知力": "ум",
    "智力": "ум", "精神": "дух", "意志": "дух",
})


def trait_from_word(word: str) -> str:
    low = (word or "").strip().lower()
    for key_name, trait in TRAIT_BY_WORD.items():
        if key_name in low:
            return trait
    return ""


def traits_from_sheet(strong: str, weak: str) -> dict[str, int]:
    total = {"тело": 0, "ловкость": 0, "ум": 0, "дух": 0}
    plus = trait_from_word(strong)
    minus = trait_from_word(weak)
    if plus:
        total[plus] = 2
    if minus and minus != plus:
        total[minus] = -1
    return total
