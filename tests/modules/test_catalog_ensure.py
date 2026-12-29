"""Restore a selected module set from an authenticated local catalog."""

import hashlib
import json
from pathlib import Path

import pytest

from ely.catalog import select
from tools.package_modules import build_catalog


@pytest.fixture
def release(tmp_path):
    catalog = tmp_path / "catalog"
    home = tmp_path / "profile"
    home.mkdir()
    config = tmp_path / "config"
    config.mkdir()
    build_catalog(["skills", "verify", "rss", "traits", "voice", "goals"], catalog)
    index = catalog / "catalog.json"

    def run(*names, **opts):
        select(str(index), hashlib.sha256(index.read_bytes()).hexdigest(), list(names),
               home, config_dir=config, **opts)

    return home, config / "ely.toml", catalog, run


@pytest.mark.parametrize("locale", ["en", "ru", "ja", "zh"])
def test_ensure_only_fetches_missing_archives(release, locale):
    home, config, catalog, run = release
    config.write_text(f'locale = "{locale}"\n')
    run("skills", "verify")
    root = home / "plugins"
    for name in ("skills", "verify"):
        (catalog / (name + ".zip")).unlink()
    before = (root / "skills/plugin.py").stat()
    run("skills", "verify", "rss", ensure=True, dry_run=True)
    assert not (root / "rss").exists()
    run("skills", "verify", "rss", ensure=True)
    (catalog / "rss.zip").unlink()
    run("skills", "verify", "rss", ensure=True)
    assert (root / "rss/plugin.py").exists()
    assert (root / "skills/plugin.py").stat().st_mtime_ns == before.st_mtime_ns
    assert (root / "verify/spell.py").exists() == (locale == "ru")
    assert (root / "skills/bundled/russian-style/SKILL.md").exists() == (locale == "ru")
    with pytest.raises(FileExistsError):
        run("skills")


@pytest.mark.parametrize("change", ["code", "extra", "deleted", "link", "nested", "locale"])
def test_ensure_refuses_drift_before_any_write(release, change):
    home, config, catalog, run = release
    config.write_text('locale = "ru"\n')
    run("skills")
    root = home / "plugins/skills"
    path = root / "plugin.py"
    if change == "code":
        path.write_text("raise RuntimeError('never import this')")
    elif change == "extra":
        (root / "other.py").write_text("pass")
    elif change == "deleted":
        (root / "bundled/russian-style/SKILL.md").unlink()
    elif change == "link":
        backup = home / "original.py"
        path.rename(backup)
        path.symlink_to(backup)
    elif change == "nested":
        (root / "bundled/link").symlink_to(home, target_is_directory=True)
    else:
        config.write_text('locale = "ja"\n')
    before = path.read_bytes()
    (catalog / "rss.zip").unlink()
    with pytest.raises(ValueError, match="skills"):
        run("rss", "skills", ensure=True)
    assert path.read_bytes() == before
    assert not (home / "plugins/rss").exists()


def test_ensure_revalidates_before_activation(release, monkeypatch):
    home, _, _, run = release
    run("rss")
    real = Path.write_bytes

    def concurrent_edit(path, data):
        if path.name == "traits.zip":
            (home / "plugins/rss/plugin.py").write_text("# changed")
        return real(path, data)

    monkeypatch.setattr(Path, "write_bytes", concurrent_edit)
    with pytest.raises(ValueError, match="rss"):
        run("rss", "traits", ensure=True)
    assert not (home / "plugins/traits").exists()


def test_ensure_requires_verifiable_existing_files(release):
    home, _, catalog, run = release
    index = catalog / "catalog.json"
    doc = json.loads(index.read_bytes())
    doc["modules"]["rss"].pop("installed_sha256", None)
    index.write_text(json.dumps(doc))
    run("rss")
    with pytest.raises(ValueError, match="rss"):
        run("rss", "traits", ensure=True)
    assert not (home / "plugins/traits").exists()


def test_transitive_dependency_is_checked_even_if_not_named(release):
    home, config, catalog, run = release
    config.write_text('locale = "en"\n')
    run("verify")
    checker = home / "plugins/verify/chain.py"
    checker.write_bytes(checker.read_bytes() + b"\n")
    (catalog / "goals.zip").unlink()
    with pytest.raises(ValueError, match="verify"):
        run("goals", ensure=True)
    assert not (home / "plugins/goals").exists()


def test_staged_payload_must_match_catalog_before_activation(release):
    home, _, catalog, run = release
    index = catalog / "catalog.json"
    doc = json.loads(index.read_bytes())
    hashes = doc["modules"]["traits"]["installed_sha256"]
    hashes.update(dict.fromkeys(hashes, "0" * 64))
    index.write_text(json.dumps(doc))
    with pytest.raises(ValueError, match="traits"):
        run("rss", "traits", ensure=True)
    assert not (home / "plugins").exists()


def test_ensure_does_not_keep_russian_voice_in_other_profiles(release):
    home, config, _, run = release
    config.write_text('locale = "ru"\n')
    run("voice")
    config.write_text('locale = "zh"\n')
    with pytest.raises(ValueError, match="voice"):
        run("voice", "rss", ensure=True)
    assert not (home / "plugins/rss").exists()


@pytest.mark.parametrize("ensure", [False, True])
def test_language_change_during_staging_keeps_the_new_profile(release, monkeypatch, ensure):
    from ely import catalog

    home, config, _, run = release
    config.write_text('locale = "ru"\n')
    install = catalog.install

    def change_language(*args, **kwargs):
        folder = install(*args, **kwargs)
        assert (folder / "bundled/russian-style/SKILL.md").is_file()
        config.write_text('locale = "ja"\n')
        return folder

    monkeypatch.setattr(catalog, "install", change_language)
    with pytest.raises(ValueError, match="language changed"):
        run("skills", ensure=ensure)
    assert config.read_text() == 'locale = "ja"\n'
    assert not (home / "plugins").exists()


@pytest.mark.parametrize("ensure", [False, True])
def test_redirected_module_directory_stops_activation(release, monkeypatch, ensure):
    from ely import catalog

    home, _, _, run = release
    other = home.parent / "other"
    other.mkdir()
    install = catalog.install

    def redirect(*args, **kwargs):
        folder = install(*args, **kwargs)
        (home / "plugins").symlink_to(other, target_is_directory=True)
        return folder

    monkeypatch.setattr(catalog, "install", redirect)
    with pytest.raises(ValueError, match="Redirected plugins directory"):
        run("rss", ensure=ensure)
    assert not list(other.iterdir())
    assert (home / "plugins").is_symlink()


@pytest.mark.parametrize(
    "original,language",
    [(None, "ru"), (None, "ja"), (None, "zh"), ("# existing profile\n", "en")],
)
def test_standard_uses_the_same_language_for_selection_and_reopen(
    release, monkeypatch, original, language,
):
    from ely.i18n import installation_locale

    home, config, catalog, run = release
    index = catalog / "catalog.json"
    doc = json.loads(index.read_bytes())
    doc["standard"] = {
        "modules": ["skills", "voice", "rss"],
        "services": [], "disabled": ["rss"], "channels": {},
    }
    index.write_text(json.dumps(doc))
    if original is not None:
        config.write_text(original)
    monkeypatch.setenv("ELY_LOCALE", language if original is None else "ru")
    run("standard")
    monkeypatch.delenv("ELY_LOCALE")
    assert installation_locale(config) == language
    if original:
        assert config.read_text().startswith(original)
    assert (home / "plugins/voice").exists() == (language == "ru")
    assert (home / "plugins/skills/bundled/russian-style").exists() == (language == "ru")
    before = config.read_bytes()
    run("standard", ensure=True)
    assert config.read_bytes() == before
