from types import SimpleNamespace

from plugins.gm import languages


def npc(name="Эльрик", who="эльф", card=None, langs=None):
    return SimpleNamespace(name=name, who=who, card=card or {"раса": "эльф"}, bond="")


def test_language_aliases_share_one_canonical_name():
    world = languages.record({}, "Мира", "русский язык; по-английски")
    assert languages.of(world, "Мира") == ["русский", "английский"]
    world = languages.record(world, "Мира", "+ на русском")
    assert languages.of(world, "Мира") == ["русский", "английский"]


def test_species_specific_native_language_wins_over_generic_beastfolk():
    wolf = npc("Волчий страж", "антро-волк", {"раса": "антро-волк"})
    assert languages.native(wolf) == "волчий"


def test_common_is_not_a_universal_translator_in_modern_world():
    world = languages.record({}, "Мира", "общий")
    japanese = npc("Аки", "японка", {"раса": "японка"})
    assert languages.strangers(world, "Мира", [japanese], local=True) == [
        ("Аки", ["японский"])
    ]


def test_standing_near_silent_speaker_does_not_advance_language():
    class Party:
        def __init__(self):
            self.data = languages.record({}, "Мира", "русский")
            self.near = [npc()]

        def world(self):
            return self.data

        def set_world(self, data):
            self.data = data

        def near_npcs(self):
            return self.near

        def era(self):
            return "современность"

    party = Party()
    hero = SimpleNamespace(name="Мира")
    assert (
        languages.after_turn(
            party, hero, "Вы стоите рядом молча.", "Молча смотрю на эльфа.", ""
        )
        == []
    )
    assert languages.level(party.data, "Мира", "эльфийский") == 0


def test_hearing_unknown_language_advances_only_that_language():
    class Party:
        def __init__(self):
            self.data = languages.record({}, "Мира", "русский")
            self.near = [npc()]

        def world(self):
            return self.data

        def set_world(self, data):
            self.data = data

        def near_npcs(self):
            return self.near

        def era(self):
            return "современность"

    party = Party()
    hero = SimpleNamespace(name="Мира")
    languages.after_turn(
        party, hero, "Эльрик говорит на эльфийском: «Аэ, лириэн».", "Слушаю его.", ""
    )
    assert languages.level(party.data, "Мира", "эльфийский") == 1
    assert languages.level(party.data, "Мира", "орочий") == 0


def test_language_lesson_gives_faster_progress_and_threshold_note():
    world, note = languages.study({}, "Мира", "по-эльфийски", 30)
    assert languages.level(world, "Мира", "эльфийский") == 30
    assert "отдельные слова" in note
    world, note = languages.study(world, "Мира", "эльфийский язык", 40)
    assert languages.level(world, "Мира", "эльфийский") == 70
    assert "теперь говорит" in note
    assert "эльфийский" in languages.of(world, "Мира")


def test_unknown_speech_prompt_forbids_hero_from_answering_unheard_content():
    world = languages.record({}, "Мира", "русский")
    text = languages.line(world, "Мира", [npc()])
    assert "НЕ пересказывай смысл" in text
    assert "НЕ давай героине отвечать на неслышанное содержание" in text


def test_fantasy_hero_without_explicit_languages_defaults_to_common():
    elven_npc = npc("Эльрик", "эльф", {"раса": "эльф"})
    assert languages.strangers({}, "Мира", [elven_npc], local=False) == [
        ("Эльрик", ["эльфийский"])
    ]
    assert languages.strangers({}, "Мира", [elven_npc], local=True) == []
