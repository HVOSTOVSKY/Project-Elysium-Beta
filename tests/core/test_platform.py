from ely import hardware as hw
from ely.kernel.config import Config
from ely.paths import resolve_paths


def test_platform_profiles(tmp_path):
    assert (
        resolve_paths({}, "linux", tmp_path).data == tmp_path / ".local/share/Elysium"
    )
    assert (
        resolve_paths({"LOCALAPPDATA": str(tmp_path)}, "win32", tmp_path).data
        == tmp_path / "Elysium"
    )
    assert (
        resolve_paths({}, "darwin", tmp_path).data
        == tmp_path / "Library/Application Support/Elysium"
    )
    assert resolve_paths(
        {"XDG_DATA_HOME": "relative"}, "linux", tmp_path
    ).data.is_absolute()
    for system in ("linux", "win32", "darwin"):
        profile = resolve_paths({"ELY_HOME": str(tmp_path)}, system, tmp_path)
        assert profile.data == tmp_path
        assert all(
            p.is_relative_to(tmp_path)
            for p in (profile.config, profile.cache, profile.state)
        )


def test_profile_switch_does_not_reuse_first_database(monkeypatch, tmp_path):
    for name in ("First", "夏"):
        home = tmp_path / name
        monkeypatch.setenv("ELY_HOME", str(home))
        cfg = Config.load()
        assert cfg.paths.db.parent == cfg.paths.home == home
        assert cfg.plugins.dirs == [str(home / "plugins")]
        assert cfg.paths.workdir.is_relative_to(home)


def test_priority_and_budget():
    gpu = hw.Device
    plan = hw.plan(
        16384, 10240, [gpu("cuda", "busy", 16000, 100), gpu("cuda", "ok", 8192, 6000)]
    )
    assert plan.device.name == "ok" and 0 < plan.vram_mb < 6000
    assert plan.ram_mb < 10240 and plan.context > 2048
    assert hw.plan(4096, 400, []).context == 2048
    assert hw.plan(4096, 400, [gpu("cuda", "full", 8000, 0)]).device.backend == "cpu"
    apple = hw.plan(16384, 9000, [gpu("metal", "unified", 16384, 9000)])
    assert apple.vram_mb + apple.ram_mb < 9000


def test_command_probes(monkeypatch):
    for key in ("CUDA_VISIBLE_DEVICES", "HIP_VISIBLE_DEVICES", "ROCR_VISIBLE_DEVICES"):
        monkeypatch.delenv(key, raising=False)
    reports = {
        "nvidia-smi": "Mock GPU, 12288, 7424\nBroken, ?, ?",
        "rocm-smi": '{"card0":{"VRAM Total Memory (B)":"8589934592","VRAM Total Used Memory (B)":"1073741824"}}',
        "vulkaninfo": "GPU0:\n deviceName = llvmpipe\n deviceType = PHYSICAL_DEVICE_TYPE_CPU\nGPU1:\n deviceType = PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU\n deviceName = Test Graphics",
    }
    result = list(
        hw.devices(lambda *args: reports.get(args[0], ""), "linux", 16000, 8000)
    )
    assert [(d.backend, d.free_mb) for d in result] == [
        ("cuda", 7424),
        ("rocm", 7168),
        ("vulkan", 0),
    ]
    assert not list(hw.devices(lambda *_: "garbage", "linux", 0, 0))

    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "-1")
    masked = hw.devices(lambda *args: reports.get(args[0], ""), "linux", 16000, 8000)
    assert [device.backend for device in masked] == ["rocm", "vulkan"]


def test_profile_limits_honour_explicit_values(monkeypatch, tmp_path):
    monkeypatch.setenv("ELY_HOME", str(tmp_path))
    monkeypatch.setattr(hw, "detect", lambda: hw.plan(8192, 5000, []))
    (tmp_path / "ely.toml").write_text(
        "[model]\nctx=3072\n[profiles.small]\nthreads=2\n", encoding="utf-8"
    )
    cfg = Config.load()
    assert cfg.model.ctx == 3072 and cfg.model.max_tokens <= 1536
    assert cfg.profiles["small"].threads == 2 and cfg.profiles["small"].ngl == 0


def test_env_is_local_to_one_profile(tmp_path, monkeypatch):
    import os

    for key in ("ELY_API_KEY", "ELY_MODEL_URL", "ELY_TELEGRAM_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    a, b = tmp_path / "first", tmp_path / "second"
    a.mkdir()
    (a / ".env").write_text(
        "ELY_MODEL_URL=https://example.org/v1\nELY_API_KEY=test-only\nELY_TELEGRAM_TOKEN=local-only\n",
        encoding="utf-8",
    )
    first = Config.load(a / "ely.toml")
    second = Config.load(b / "ely.toml")
    assert first.model.api_key == "test-only" and first.telegram.token == "local-only"
    assert "test-only" not in repr(first) and "local-only" not in repr(first)
    assert "ELY_API_KEY" not in os.environ and not second.telegram.token
    assert second.model.api_key != "test-only"


def test_unbound_key_is_not_sent_to_default_server(monkeypatch, tmp_path):
    monkeypatch.setenv("ELY_API_KEY", "hosted-model-only")
    monkeypatch.delenv("ELY_MODEL_URL", raising=False)
    cfg = Config.load(tmp_path / "ely.toml")
    assert not cfg.model.api_key
