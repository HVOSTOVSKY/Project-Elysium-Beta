"""Speech settings must resolve before probing local engines or launching workers."""

import os
from pathlib import Path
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


@pytest.mark.parametrize("mode", ["speak", "revoice"])
def test_unusable_cosy_interpreter_never_borrows_vram(tmp_path, monkeypatch, mode):
    from plugins.tts import cosyvoice

    root = tmp_path / "声"
    python = root / "venv/bin/python"
    sample = root / "source.wav"
    for path in (python, sample, root / "cosyvoice3.yaml", root / "cosyvoice/cli/cosyvoice.py"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture")
    options = {
        "cosy_python": str(python), "cosy_sample": str(sample),
        "cosy_model": str(root), "cosy_root": str(root), "cosy_prompt": "hello",
    }
    models = SimpleNamespace(
        current="chat", release_vram=lambda: pytest.fail("unexpected VRAM loan")
    )
    engine = cosyvoice.CosyVoiceEngine(tmp_path, None, models=models, options=options)
    python.chmod(0o700)
    assert engine.available()
    python.chmod(0o600)
    if os.name == "nt":
        monkeypatch.setattr(os, "access", lambda path, flag: path != python)
    with pytest.raises(cosyvoice.CosyVoiceError, match="CosyVoice3"):
        if mode == "speak":
            engine.speak("hello", root / "out.ogg")
        else:
            engine.revoice(sample, root / "out.ogg")
    assert not engine.available()
    assert not (root / "out.ogg").exists()
    if os.name != "nt":
        python.chmod(0o700)
        assert engine.available()


def test_unusable_zonos_binary_is_not_started(tmp_path, monkeypatch):
    from plugins.tts import zonos

    for name in zonos.NEEDED:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture")
    server = tmp_path / zonos.NEEDED[0]
    engine = zonos.ZonosEngine(tmp_path, tmp_path / "voices", None)
    monkeypatch.setattr(engine, "_ping", lambda: False)
    monkeypatch.setattr(zonos.subprocess, "Popen", lambda *a, **kw: pytest.fail("unexpected launch"))
    server.chmod(0o700)
    assert engine.available()
    server.chmod(0o600)
    if os.name == "nt":
        monkeypatch.setattr(os, "access", lambda path, flag: path != server)
    with pytest.raises(zonos.ZonosError, match="ZONOS3"):
        engine._ensure()
    assert not engine.available()
    assert not (tmp_path / "elysium-server.log").exists()
    if os.name != "nt":
        server.chmod(0o700)
        assert engine.available()


@pytest.mark.parametrize("service", ["cosy", "zonos"])
@pytest.mark.parametrize("failure", ["probe", "read"])
def test_offline_voice_weights_recover_without_restart(tmp_path, monkeypatch, service, failure):
    from plugins.tts import cosyvoice, zonos

    if service == "cosy":
        engine = cosyvoice.CosyVoiceEngine(tmp_path, None, options={"cosy_sample": str(tmp_path / "ref.wav")})
        weight = engine.model / "cosyvoice3.yaml"
        required = (engine.python, engine.root / "cosyvoice/cli/cosyvoice.py", weight, engine.reference)
    else:
        engine = zonos.ZonosEngine(tmp_path, tmp_path / "voices", None)
        required = tuple(tmp_path / name for name in zonos.NEEDED)
        weight = required[1]
    for path in required:
        assert path.is_relative_to(tmp_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(mode=0o700)
    assert engine.available()
    original = Path.is_file
    access = os.access

    def unavailable(path, *args, **kwargs):
        if path == weight:
            raise PermissionError("offline")
        return original(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        if failure == "probe":
            patch.setattr(Path, "is_file", unavailable)
        else:
            patch.setattr(os, "access", lambda path, flag: path != weight and access(path, flag))
        assert not engine.available()
    assert engine.available()
