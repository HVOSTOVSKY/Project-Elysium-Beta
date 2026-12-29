"""Read earlier profiles explicitly without rewriting settings or loading optional modules."""

import os
from types import SimpleNamespace

import pytest

from ely.kernel import Config
from plugins.stt.plugin import Speech


@pytest.fixture
def profile(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("ELY_HOME", str(tmp_path))
    monkeypatch.setenv("ELY_LEGACY_PROFILE", "1")
    monkeypatch.delenv("ELY_LOCALE", raising=False)
    path = tmp_path / "ely.toml"
    path.write_text("""
[model]
name="Demo"
[profiles.fast]
ctx=8192
ngl=0
threads=2
[profiles.main]
gguf="local.gguf"
[profiles.main.presets.chat]
top_k=23
[stt]
enabled=true
[tts]
enabled=true
[telegram]
allowed_chats=[17, 19]
admin_chats=[17]
""")
    return path


def test_classic_profile_is_an_explicit_read_only_choice(profile, monkeypatch):
    before = profile.read_bytes()
    cfg = Config.load(profile)
    assert (cfg.locale, cfg.model.ctx, cfg.model.max_tokens) == ("ru", 40960, 4096)
    assert cfg.telegram.allowed_chats == ["17", "19"] and cfg.telegram.admin_chats == [
        "17"
    ]
    assert not cfg.telegram.notifications and not cfg.telegram.attachments
    assert [(p.ctx, p.ngl, p.threads) for p in cfg.profiles.values()] == [
        (8192, 0, 2),
        (40960, 99, 8),
    ]
    assert cfg.profiles["main"].presets["chat"]["top_k"] == 23
    assert cfg.stt["engine"] == "gigaam" and cfg.stt["download"] is False
    assert cfg.tts["engine"] == "zonos"
    monkeypatch.delenv("ELY_LEGACY_PROFILE")
    ordinary = Config.load(profile)
    assert (
        ordinary.locale == "en"
        and "engine" not in ordinary.stt
        and "engine" not in ordinary.tts
    )
    assert profile.read_bytes() == before


def test_explicit_locale_engines_and_limits_survive(profile):
    profile.write_text("""
locale="ja"
[model]
ctx=2048
max_tokens=400
[tts]
engine="espeak-library"
[stt]
engine="whisper.cpp"
python="selected"
download=true
""")
    cfg = Config.load(profile)
    assert (cfg.locale, cfg.model.ctx, cfg.model.max_tokens) == ("ja", 2048, 400)
    assert cfg.stt == {"engine": "whisper.cpp", "python": "selected", "download": True}
    assert cfg.tts["engine"] == "espeak-library"


def test_disabled_speech_stays_disabled(profile):
    profile.write_text("""
[plugins]
disabled=["rss", "tts"]
[tts]
enabled=false
[stt]
enabled=false
""")
    cfg = Config.load(profile)
    assert cfg.plugins.disabled == ["rss", "tts", "stt"]
    assert "engine" not in cfg.stt and "engine" not in cfg.tts


def test_no_classic_language_model_for_overridden_locale(profile, monkeypatch):
    monkeypatch.setenv("ELY_LOCALE", "zh")
    cfg = Config.load(profile)
    assert (
        cfg.locale == "zh" and "engine" not in cfg.stt and cfg.stt["download"] is False
    )


def test_classic_cached_speech_uses_complete_checkpoint_only(profile):
    cache = profile.parent / ".cache" / "gigaam"
    cache.mkdir(parents=True)
    model = cache / "v3_e2e_rnnt.ckpt"
    model.write_bytes(b"model")
    executable = "Scripts/python.exe" if os.name == "nt" else "bin/python"
    python = profile.parent / "venvs" / "stt" / executable
    python.parent.mkdir(parents=True)
    python.touch()
    cfg = Config.load(profile)
    plugin = Speech()
    plugin.setup(SimpleNamespace(cfg=cfg))
    assert plugin.checkpoint.path != model and not plugin.download
    (cache / "v3_e2e_rnnt_tokenizer.model").write_bytes(b"vocab")
    plugin.setup(SimpleNamespace(cfg=Config.load(profile)))
    assert plugin.checkpoint.path == model and not plugin.download
    assert plugin.python == python


def test_missing_profile_retains_public_defaults(profile):
    profile.unlink()
    cfg = Config.load(profile)
    assert cfg.locale == "en" and not cfg.legacy_profile and not cfg.raw_sections
