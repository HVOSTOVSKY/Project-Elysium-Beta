"""Speech settings must resolve before probing local engines or launching workers."""

from types import SimpleNamespace

import pytest

from plugins.tts.plugin import Voice


@pytest.mark.parametrize("key", ["cosy_root", "cosy_python", "cosy_model", "cosy_sample", "out"])
def test_home_relative_voice_paths(tmp_path, monkeypatch, key):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    folder = tmp_path / "Библиотека 声"
    profile = tmp_path / "profile"
    paths = {
        "cosy_root": folder / "CosyVoice",
        "cosy_python": folder / "venv/bin/python",
        "cosy_model": folder / "weights",
        "cosy_sample": folder / "voice.wav",
        "out": folder / "recordings",
    }
    for file in (
        paths["cosy_python"], paths["cosy_sample"],
        paths["cosy_model"] / "cosyvoice3.yaml",
        paths["cosy_root"] / "cosyvoice/cli/cosyvoice.py",
    ):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.touch(mode=0o700)
    raw = {name: str(path) for name, path in paths.items()}
    raw.update(engine="zonos", cosy_prompt="test")
    raw[key] = "~/" + paths[key].relative_to(tmp_path).as_posix()
    cfg = SimpleNamespace(paths=SimpleNamespace(home=profile), raw_sections={"tts": raw},
                          tts=raw, locale="ru")
    service = Voice()
    service.setup(SimpleNamespace(cfg=cfg, home=profile, log=None))
    engine = service.advanced.cosy
    assert engine.available()
    argv = engine._start_worker("cpu").argv()
    assert argv[0] == str(paths["cosy_python"])
    for flag, name in (("--root", "cosy_root"), ("--model", "cosy_model")):
        assert argv[argv.index(flag) + 1] == str(paths[name])
    assert engine.reference == paths["cosy_sample"]
    assert engine.prompt == "test"
    assert service.out == paths["out"]
    assert not service.out.exists()


def test_zonos_launch_uses_the_checked_files_after_chdir(tmp_path, monkeypatch):
    from pathlib import Path
    from plugins.tts import zonos

    monkeypatch.chdir(tmp_path)
    root = tmp_path / "Голос 3"
    for name in zonos.NEEDED:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(mode=0o700)
    engine = zonos.ZonosEngine(Path(root.name), tmp_path / "voices", SimpleNamespace(info=lambda *args: None))
    assert engine.available()
    monkeypatch.setattr(engine, "_ping", lambda: engine._proc is not None)

    def spawn(args, *, cwd, **kwargs):
        assert (Path(cwd) / args[0]).absolute() == root / zonos.NEEDED[0]
        assert (Path(cwd) / args[1]).absolute() == root / "gguf/backbone-ptq.gguf"
        return SimpleNamespace(poll=lambda: None)

    monkeypatch.setattr(zonos.subprocess, "Popen", spawn)
    engine._ensure()
