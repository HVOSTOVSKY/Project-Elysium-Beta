"""Use hardware probes only when deriving defaults for a model profile."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from ely.kernel import Config, config


@pytest.mark.parametrize("classic", [False, True])
def test_fixed_profile_skips_device_detection(tmp_path, monkeypatch, classic):
    monkeypatch.setenv("ELY_LEGACY_PROFILE", "1" if classic else "0")
    monkeypatch.setenv("ELY_HOME", str(tmp_path))
    probe = Mock(return_value=SimpleNamespace(context=3072, threads=3))
    monkeypatch.setattr(config.hardware, "detect", probe)
    path = tmp_path / "ely.toml"
    path.write_text("[model]\nctx=8192\n[profiles.fast]\nctx=4096\nthreads=2\n")
    cfg = Config.load(path)
    assert (cfg.model.ctx, cfg.profiles["fast"].threads) == (8192, 2)
    probe.assert_not_called()
    path.write_text("[model]\nctx=4096\n[profiles.fast]\nthreads=2\n[profiles.other]\nctx=1024\n")
    cfg = Config.load(path)
    expected = (40960, 8) if classic else (3072, 3)
    assert (cfg.profiles["fast"].ctx, cfg.profiles["other"].threads) == expected
    assert cfg.profiles["fast"].threads == 2 and cfg.profiles["other"].ctx == 1024
    assert probe.call_count == int(not classic)
    probe.reset_mock()
    path.write_text("[model]\nname='Chat'\n")
    assert Config.load(path).model.ctx == (40960 if classic else 3072)
    assert probe.call_count == int(not classic)


def test_preset_warnings_distinguish_provider_options_from_typos(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("ELY_HOME", str(tmp_path))
    path = tmp_path / "ely.toml"
    path.write_text("""
[model]
ctx = 4096
[model.presets.craft]
presence_penalty = 0.15
repetition_penalty = 1.1
enable_thinking = true
reasoning_effort = "low"
[model.presets.editing]
top_k = 11
temprature = 0.3
[model.presets.editing.chat_template_kwargs]
enable_thinking = false
[profiles.fast]
ctx = 4096
threads = 2
[profiles.fast.presets.chat]
reasoning_budget_tokens = 1024
""")
    with caplog.at_level("WARNING", logger="ely.config"):
        cfg = Config.load(path)
    assert "model.presets.craft" not in caplog.text
    assert "profiles.fast.presets.chat" not in caplog.text
    assert cfg.profiles["fast"].presets["chat"]["reasoning_budget_tokens"] == 1024
    warnings = [r.getMessage() for r in caplog.records if "model.presets." in r.getMessage()]
    assert len(warnings) == 1
    assert "model.presets.editing.temprature" in warnings[0]
    assert "будет применён" not in warnings[0]
    assert cfg.model.presets["editing"]["temprature"] == 0.3
    assert cfg.model.presets["craft"]["presence_penalty"] == 0.15
    assert cfg.model.presets["craft"]["top_p"] == 0.95


def test_malformed_preset_does_not_break_other_requests(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("ELY_HOME", str(tmp_path))
    path = tmp_path / "ely.toml"
    path.write_text("""
[model]
ctx = 4096
[model.presets]
chat = "private-value"
[model.presets.code]
top_p = 0.2
[profiles.fast]
ctx = 4096
threads = 2
[profiles.fast.presets]
editing = ["bad"]
[profiles.fast.presets.chat]
temperature = 0.4
""")
    cfg = Config.load(path)
    assert cfg.model.presets["chat"] == config.DEFAULT_PRESETS["chat"]
    assert cfg.model.presets["code"]["top_p"] == 0.2
    assert cfg.profiles["fast"].presets == {"chat": {"temperature": 0.4}}
    assert "model.presets.chat" in caplog.text
    assert "profiles.fast.presets.editing" in caplog.text
    assert "private-value" not in caplog.text
