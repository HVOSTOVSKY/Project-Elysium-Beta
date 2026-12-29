"""Check the opt-in forum configuration and a minimal GM installation."""

import tomllib

import pytest

import install as installer
from ely.kernel.config import Config


def options(home):
    return [
        "--home",
        str(home),
        "--modules",
        "core,gm",
        "--channels",
        "telegram",
        "--model",
        "fixture",
        "--telegram-users",
        "73",
        "--telegram-owner",
        "72",
        "--yes",
    ]


def test_minimal_campaign_install_contains_controls_and_records_only_named_players(
    tmp_path, monkeypatch
):
    home = tmp_path / "Test profile"
    monkeypatch.setenv("ELY_TELEGRAM_TOKEN", "fixture")
    assert (
        installer.main(
            options(home)
            + ["--telegram-game-group=-1007:72,73", "--telegram-game-group=-1008:73"]
        )
        == 0
    )
    assert (home / "plugins/telegram/forum.py").is_file()
    assert (home / "plugins/gm/plugin.py").is_file()
    cfg = Config.load(home / "ely.toml")
    assert cfg.telegram.game_groups == {"-1007": ["72", "73"], "-1008": ["73"]}
    assert cfg.telegram.admin_chats == ["72"]
    assert cfg.telegram.allowed_chats == ["73", "72"]


def test_minimal_game_without_groups(tmp_path):
    a = installer.options(options(tmp_path / "home"))
    assert "telegram_tools" in a.modules
    cfg = tomllib.loads(
        installer.config(a, installer.resolve([*a.modules, *a.channels]))
    )
    assert "game_groups" not in cfg["telegram"]


@pytest.mark.parametrize(
    "raw",
    [
        "73:72",
        "-1007:",
        "-1007:74",
        "-1007:72,",
        "-1007:0",
        "-1007:72,73,-2",
        "-02:72",
        "-1007:７２",
        "-1007:72:73",
    ],
)
def test_bad_forum_configuration_is_rejected(raw, tmp_path):
    with pytest.raises(ValueError, match="Telegram"):
        installer.options(options(tmp_path / "home") + ["--telegram-game-group=" + raw])


def test_forum_cannot_be_enabled_without_game_or_be_specified_twice(tmp_path):
    opts = options(tmp_path / "app")
    group = "--telegram-game-group=-1007:72"
    with pytest.raises(ValueError, match="Telegram"):
        installer.options([*opts, group, group])
    opts[opts.index("core,gm")] = "core"
    with pytest.raises(ValueError, match="Telegram"):
        installer.options([*opts, group])


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_wizard_forum_group_list_is_optional(monkeypatch, tmp_path, lang):
    root = tmp_path / "app"
    t = installer.pack(lang)["setup"]
    monkeypatch.setenv("ELY_TELEGRAM_TOKEN", "fixture")
    prompts = []

    def ask(label, default=""):
        prompts.append(label)
        return "-1007:73" if label == t["forum_groups"] else default

    monkeypatch.setattr(installer, "ask", ask)
    monkeypatch.setattr(installer, "yes", lambda *_: False)
    a = installer.options([*options(root)[:-1], "--locale", lang])
    assert t["forum_groups"] in prompts
    assert a.game_groups == {"-1007": ["73"]}
