"""Load a complete locale from a source checkout or installed package."""

import os
import tomllib
from functools import cache
from pathlib import Path

LANGUAGES = ("en", "ru", "ja", "zh")


RUSSIAN_SKILLS = frozenset({
    "russian-editing", "russian-grammar", "russian-style",
    "russian-typography", "translation-en-ru",
})
RUSSIAN_CHECKS = frozenset({"grammar.py", "spell.py", "prose.py", "rus_lint.py", "style_ru.py", "словарь.txt"})


def includes_asset(module: str, path: str, locale: str) -> bool:
    """Select optional language resources without disabling shared code checks."""
    if locale not in LANGUAGES:
        raise ValueError("Unsupported locale")
    if locale == "ru":
        return True
    if module == "stt" and path in {"worker.py", "split.py", "checkpoints.py"}:
        return False
    if module == "skills" and path.startswith("bundled/"):
        return path.split("/")[1] not in RUSSIAN_SKILLS
    return module != "verify" or path not in RUSSIAN_CHECKS


def installation_locale(config: Path) -> str:
    """Use the target profile, including installations with a separate config root."""
    if config.is_symlink():
        raise ValueError("Redirected profile configuration")
    if not config.exists():
        return os.environ.get("ELY_LOCALE") or "en"
    with config.open("rb") as stream:
        return tomllib.load(stream).get("locale", "en")


_EDITOR = (
    "alias", "archived", "assign", "assigned", "backstory", "beauty",
    "blank", "complete", "completed", "fail", "failed", "id_auto",
    "id_contacts", "id_man", "id_no", "id_unsure", "id_woman", "id_yes",
    "identity", "link_clues", "lock", "look", "makeup", "nails",
    "nails_off", "new_clue", "new_quest", "new_step", "no_quests", "permanent",
    "pose", "refuted", "role", "standing", "step", "unlock",
    "unverified", "verified", "wash_face",
)
_STYLE = {
    "губы": "lips",
    "веки": "eyelids",
    "щёки": "cheeks",
    "коралл": "coral",
    "слива": "plum",
    "роза": "rose",
    "графит": "graphite",
    "серебро": "silver",
    "лаванда": "lavender",
    "персик": "peach",
    "цвет": "color",
    "форма": "shape",
    "длина": "length",
    "прозрачный": "transparent",
    "овал": "oval",
    "квадрат": "square",
    "миндаль": "almond",
    "короткие": "short",
    "средние": "medium",
    "длинные": "long",
    "дневной": "daytime",
    "вечерний": "evening",
    "сценический": "stage",
    "нейтральный": "neutral",
    "контрастный": "contrast",
    "покрытие": "nail_finish",
    "лак": "polish",
    "гель-лак": "gel_polish",
    "шеллак": "shellac",
    "наращённые (гель)": "gel_extensions",
    "акрил": "acrylic",
}


def profile_locale(cfg) -> str:
    """Older profiles predate the locale field. An explicit profile always wins."""
    value = getattr(cfg, "locale", None)
    if isinstance(value, str) and value:
        return value
    return os.environ.get("ELY_LOCALE") or "en"


def response_language(cfg) -> str:
    """Use a fixed language name, never arbitrary configuration in a model instruction."""
    return {"en": "English", "ru": "Russian", "zh": "Simplified Chinese",
            "ja": "Japanese"}.get(profile_locale(cfg), "English")


@cache
def pack(code="en"):
    if code not in LANGUAGES:
        raise ValueError("Unsupported locale")
    directory = Path(__file__).with_name("locales")
    if not directory.is_dir():
        directory = Path(__file__).resolve().parents[2] / "locales"
    with (directory / f"{code}.toml").open("rb") as stream:
        profile = tomllib.load(stream)
    ui = profile["workstation"]
    moves = profile["mini"]["moves"]
    for verb in (
        "appeal", "ember", "steal", "aid", "forge", "break_siege", "betray",
        "guard", "flee", "hunt", "patrol", "hospital", "look", "work", "rest", "eat",
        "heal", "attack", "death_save", "counter", "retreat", "serve", "court", "talk",
        "travel", "buy", "bandage", "cast",
    ):
        moves[verb] = profile["game"]["btn_" + verb]
    profile["mini"]["master"] = {key: ui["gm_master_" + key] for key in _EDITOR}
    profile["mini"]["style"] = {
        key: ui["gm_master_" + label] for key, label in _STYLE.items()
    }
    return profile


def tr(code, key, **values):
    section, name = key.split(".", 1)
    return pack(code)[section][name].format(**values)
