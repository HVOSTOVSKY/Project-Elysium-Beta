"""Verify locale-specific content through the real installation paths."""

import hashlib
import logging
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

import install as installer
from ely.catalog import select
from modules.agent.briefing.plugin import BriefingPlugin
from tools.package_modules import build_catalog, package

RU_SKILLS = {
    "russian-editing",
    "russian-grammar",
    "russian-style",
    "russian-typography",
    "translation-en-ru",
}
RU_CHECKS = {"grammar.py", "spell.py", "prose.py", "rus_lint.py", "style_ru.py", "словарь.txt"}


def assert_payload(home, locale):
    skills = home / "plugins/skills/bundled"
    names = {p.parent.name for p in skills.glob("*/SKILL.md")}
    assert names & RU_SKILLS == (RU_SKILLS if locale == "ru" else set())
    assert len(names - RU_SKILLS) == 43
    checks = {p.name for p in (home / "plugins/verify").iterdir()}
    assert RU_CHECKS & checks == (RU_CHECKS if locale == "ru" else set())
    assert {"chain.py", "proofread.py", "ruff.default.toml"} <= checks


@pytest.mark.parametrize("locale", installer.LANGUAGES)
def test_profile_content(tmp_path, locale):
    home = tmp_path / "profile"
    assert (
        installer.main(
            ["--yes", "--model", "test", "--locale", locale, "--home", str(home)]
        )
        == 0
    )
    assert_payload(home, locale)
    assert (home / "plugins/voice").exists() == (locale == "ru")


@pytest.mark.parametrize("locale", installer.LANGUAGES)
def test_archive_selection(tmp_path, locale):
    for name in ("skills", "verify"):
        with ZipFile(package(name, tmp_path, locale=locale)) as archive:
            assert any(
                "russian-grammar/" in p or p.endswith("/spell.py")
                for p in archive.namelist()
            ) == (locale == "ru")


@pytest.mark.parametrize("locale", installer.LANGUAGES)
def test_catalog_with_separate_config(tmp_path, locale):
    catalog = tmp_path / "catalog"
    build_catalog(["skills", "verify"], catalog)
    index = catalog / "catalog.json"
    config = tmp_path / "config"
    config.mkdir()
    (config / "ely.toml").write_text(f'locale = "{locale}"\n')
    home = tmp_path / "data"
    select(
        str(index),
        hashlib.sha256(index.read_bytes()).hexdigest(),
        ["skills", "verify"],
        home,
        config_dir=config,
    )
    assert_payload(home, locale)


@pytest.mark.parametrize(
    "locale,language",
    [("en", "English"), ("ja", "Japanese"), ("zh", "Chinese"), ("ru", "Russian")],
)
def test_briefing_uses_profile_language(locale, language):
    sent = []
    plugin = BriefingPlugin.__new__(BriefingPlugin)
    plugin.ctx = SimpleNamespace(
        cfg=SimpleNamespace(locale=locale),
        store=SimpleNamespace(interlocutor=lambda _: {}),
    )
    plugin.app = SimpleNamespace(
        registry=SimpleNamespace(services={}),
        llm=SimpleNamespace(
            health=lambda: (True, ""),
            chat=lambda messages, **kw: (
                sent.extend(messages) or SimpleNamespace(content="ok")
            ),
        ),
    )
    assert plugin._ask_model(["Rain"], "Weather") == "ok"
    assert language in sent[0]["content"]
    if locale != "ru":
        assert (
            plugin._translate_slips("English news and updates")
            == "English news and updates"
        )


@pytest.mark.parametrize("locale", ["en", "zh", "ja"])
def test_explicit_voice_is_not_speech(locale):
    with pytest.raises(ValueError, match="tts"):
        installer.options(
            ["--yes", "--locale", locale, "--model", "test", "--add", "voice"]
        )


@pytest.mark.parametrize("locale", ["en", "ja", "zh"])
def test_old_bundles_do_not_activate_russian_guides(tmp_path, locale):
    from modules.agent.skills.plugin import SkillsPlugin

    skills = SkillsPlugin.__new__(SkillsPlugin)
    ctx = SimpleNamespace(
        cfg=SimpleNamespace(
            locale=locale,
            paths=SimpleNamespace(home=tmp_path, skills=tmp_path / "skills"),
        ),
        log=logging.getLogger(),
        store=SimpleNamespace(),
    )
    old = tmp_path / "skills/core/russian-grammar/SKILL.md"
    old.parent.mkdir(parents=True)
    text = "---\nname: russian-grammar\ndescription: local edits\nstage: tested\n---\n# My edits"
    old.write_text(text)
    skills.setup(ctx)
    assert not skills.find("russian-grammar") and not skills.stock.find(
        "russian-grammar"
    )
    assert old.read_text() == text
    assert not (tmp_path / "skills/core/translation-en-ru").exists()


@pytest.mark.parametrize("locale", installer.LANGUAGES)
def test_update_uses_saved_locale_instead_of_temporary_directory(tmp_path, monkeypatch, locale):
    home = tmp_path / "Дом с пробелами"
    args = ["--yes", "--home", str(home)]
    assert installer.main([*args, "--model", "fixture", "--locale", locale]) == 0
    settings = (home / "ely.toml").read_bytes()
    opposite = "en" if locale == "ru" else "ru"
    monkeypatch.setenv("ELY_LOCALE", opposite)
    options = [*args, "--locale", opposite]
    for operation in ("--update", "--rollback"):
        assert installer.main([*options, operation]) == 0
        assert (home / "ely.toml").read_bytes() == settings
        assert (home / "plugins/voice").exists() == (locale == "ru")
        assert_payload(home, locale)
