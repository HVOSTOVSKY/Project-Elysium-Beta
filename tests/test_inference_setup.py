"""Check the credential and model boundaries of profiles made by the installer."""

import json
import tomllib
from contextlib import closing

import pytest

import install as installer
from distribution.preflight import provider_profiles
from ely import connect
from ely.app import App
from ely.kernel import Config


@pytest.mark.parametrize("mode", ["hybrid", "cloud"])
def test_unkeyed_override_never_uses_the_other_roles_key(tmp_path, monkeypatch, mode):
    monkeypatch.setenv("ELY_API_KEY", "main-secret")
    monkeypatch.setenv("ELY_IMAGE_KEY", "vision-secret")
    home = tmp_path / "Model 家"
    args = [
        "--yes",
        "--home",
        str(home),
        "--inference",
        mode,
        "--provider",
        "compatible",
        "--model",
        "assistant",
        "--channels",
        "web",
        "--modules",
        "core",
        "--role",
        "fast",
        "compatible",
        "fast",
        "http://127.0.0.1:9181/v1",
        "-",
        "--role",
        "vision",
        "compatible",
        "vision",
        "https://images.invalid",
        "ELY_IMAGE_KEY",
    ]
    if mode == "hybrid":
        args.extend(["--cloud-url", "https://code.invalid", "--code-model", "writer"])
    else:
        args.extend(["--url", "https://chat.invalid"])
    assert installer.main(args) == 0
    text = (home / "ely.toml").read_text()
    assert "main-secret" not in text and "vision-secret" not in text
    roles = tomllib.loads(text)["roles"]
    assert "key_env" not in roles["fast"]
    with closing(App(Config.load(home / "ely.toml"))) as app:
        assert not app.model_for("fast").headers
        assert app.model_for("vision").headers == {
            "Authorization": "Bearer vision-secret"
        }
        assert app.model_for("code").headers == {"Authorization": "Bearer main-secret"}
        if mode == "hybrid":
            assert not app.llm.headers


def test_explicit_role_never_guesses_credential_for_an_alternate_url(monkeypatch):
    monkeypatch.setenv("ELY_API_KEY", "primary-only")
    args = installer.options(
        [
            "--yes",
            "--model",
            "assistant",
            "--role",
            "code",
            "openai",
            "writer",
            "https://other.invalid/v1",
            "-",
        ]
    )
    with pytest.raises(ValueError, match="key_env"):
        provider_profiles(args)


@pytest.mark.parametrize("old", ["invalid", "missing-key", "different-window", "url"])
def test_installed_roles_ignore_legacy_chat_settings(tmp_path, monkeypatch, old):
    for key in ("ELY_API_KEY", "ELY_MODEL_URL", "ELY_MODEL_NAME"):
        monkeypatch.delenv(key, raising=False)
    profile = tmp_path / "ely.toml"
    profile.write_text(
        "[model]\nctx=8192\nmax_tokens=2048\n"
        '[roles.chat]\nprovider="ollama"\nmodel="current"\n'
        '[roles.fast]\nprovider="lmstudio"\nmodel="small"\n'
    )
    saved = {"model": "old", "url": "https://previous.invalid", "context": 1024}
    if old == "url":
        monkeypatch.setenv("ELY_MODEL_URL", "obsolete")
    elif old == "missing-key":
        saved["use_key"] = True
    (tmp_path / "connection.json").write_text(
        "{" if old == "invalid" else json.dumps(saved)
    )
    cfg = Config.load(profile)
    assert cfg.model.name == "current"
    for spec in cfg.roles.values():
        assert (spec.ctx, spec.max_tokens) == (8192, 2048)
        assert not spec.api_key


def test_legacy_save_reports_active_role(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ELY_HOME", str(tmp_path))
    (tmp_path / "ely.toml").write_text('[roles.chat]\nmodel="chat"\nprovider="ollama"')
    connect.main(
        ["--manual", "--url", "http://localhost:8181", "--model", "alt", "--save"]
    )
    assert "[roles.chat]" in capsys.readouterr().err
    assert json.loads((tmp_path / "connection.json").read_text())["model"] == "alt"
    assert Config.load(tmp_path / "ely.toml").model.name == "chat"


def test_chat_and_role_context_survive_update_and_rollback(tmp_path):
    home = tmp_path / "profile"
    args = ["--home", str(home), "--yes"]
    assert (
        installer.main(
            [
                *args,
                "--model",
                "assistant",
                "--context",
                "2048",
                "--role",
                "vision",
                "lmstudio",
                "vision",
                "-",
                "-",
                "--role-context",
                "vision",
                "8192",
                "--modules",
                "core",
            ]
        )
        == 0
    )
    config = home / "ely.toml"
    before = config.read_bytes()
    for action in (None, "--update", "--rollback"):
        if action:
            assert installer.main([*args, action]) == 0
        assert config.read_bytes() == before
        cfg = Config.load(config)
        assert cfg.model.ctx == 2048 and cfg.model.max_tokens <= 1024
        assert cfg.roles["vision"].ctx == 8192


@pytest.mark.parametrize("locale", ["en", "ja", "ru", "zh"])
def test_wizard_accepts_window_for_chosen_model(tmp_path, monkeypatch, locale):
    t = installer.pack(locale)["setup"]
    monkeypatch.setattr(installer, "yes", lambda question: False)

    def reply(question, default=""):
        return {t["model_window"]: "4096", t["model"]: "local"}.get(question, default)

    monkeypatch.setattr(installer, "ask", reply)
    options = installer.options(["--locale", locale, "--home", str(tmp_path)])
    assert provider_profiles(options)["chat"]["context"] == 4096


def test_context_rejects_unknown_roles_or_too_small_windows(tmp_path):
    home = tmp_path / "absent"
    base = ["--model", "chat", "--yes", "--home", str(home)]
    for extra in (["--context", "512"], ["--role-context", "fast", "8192"]):
        assert installer.main([*base, *extra]) == 2
        assert not home.exists()


@pytest.mark.parametrize("protocol", ["native", "compatible", "anthropic"])
def test_role_output_limit_survives_presets_and_overrides(protocol):
    from ely.core.llm import LLM
    from ely.kernel.config import ModelCfg

    client = LLM.isolated(ModelCfg(ctx=1024, max_tokens=512, protocol=protocol))
    payload = {"model": "local", "messages": [], "max_tokens": 3000}
    assert client._for_profile(payload.copy())["max_tokens"] == 512
    assert (
        client._for_profile(payload.copy(), {"max_tokens": 9999})["max_tokens"] == 512
    )
    assert client._for_profile(payload.copy(), {"max_tokens": 128})["max_tokens"] == 128
