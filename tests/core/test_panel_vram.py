"""Dashboard readings must not change compute budgets or expose host devices."""

import threading
import time
from types import SimpleNamespace as Params
from unittest.mock import Mock

import pytest

from ely import hardware as hw
from modules.communications.local_web.plugin import LocalWebPlugin


@pytest.fixture(autouse=True)
def isolate(monkeypatch):
    for name in (
        "ELY_VRAM_SNAPSHOT",
        "CUDA_VISIBLE_DEVICES",
        "HIP_VISIBLE_DEVICES",
        "ROCR_VISIBLE_DEVICES",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(hw, "command", Mock(return_value=""))


def panel(model=None):
    registry = Params(services={"models": model}, channels={}, plugins={})
    target = LocalWebPlugin()
    target.app = Params(status=dict, registry=registry)
    target.ctx = Params(cfg=Params())
    target.chat_runtime = target.today = dict
    target._jobs_lock = threading.Lock()
    target._jobs = {}
    return target


def test_snapshot_in_dashboard_and_owner_miniapp_only(tmp_path, monkeypatch):
    path = tmp_path / "vram"
    monkeypatch.setenv("ELY_VRAM_SNAPSHOT", str(path))
    service = Params(vram_mb=Mock(return_value=(27, 99)), alive=lambda: False)
    target = panel(service)
    auth = {"user": {"id": 1}, "role": "admin", "owner": True}
    for used in (0, 1250, 8192):
        path.write_text(f"{time.time_ns()} {used} 8192\n")
        runtime = target.status()["runtime"]
        assert (runtime["vram_free_mb"], runtime["vram_total_mb"]) == (
            8192 - used,
            8192,
        )
        assert target.telegram_home(auth, {})["vram"] == {
            "used_mb": used,
            "total_mb": 8192,
        }
    service.vram_mb.assert_not_called()
    assert hw.nvidia_free_mb() is None
    path.unlink()
    assert target.status()["runtime"]["vram_total_mb"] is None
    assert "vram" not in target.telegram_home(auth, {})
    service.vram_mb.assert_not_called()


def test_nonowner_never_probes_even_as_admin():
    service = Params(vram_mb=Mock(), alive=lambda: False)
    auth = {"user": {"id": 2}, "role": "admin", "owner": False}
    result = panel(service).telegram_home(auth, {})
    assert "vram" not in result
    service.vram_mb.assert_not_called()
    hw.command.assert_not_called()


@pytest.mark.parametrize(
    "delta,values",
    [
        (-10, "100 8192"),
        (2, "100 8192"),
        (0, "0 0"),
        (0, "2 1"),
        (0, "-1 100"),
        (0, "100 100 other"),
        (0, "100.5 800"),
        (0, "1 4" + " " * 100),
        (0, "1 18446744073709551616"),
    ],
)
def test_invalid_or_stale_reading_is_unknown(tmp_path, monkeypatch, delta, values):
    path = tmp_path / "gpu"
    monkeypatch.setenv("ELY_VRAM_SNAPSHOT", str(path))
    path.write_text(f"{time.time_ns() + delta * 10**9} {values}")
    assert hw.panel_vram() is None
    hw.command.assert_not_called()


def test_ignore_redirects_and_pipes(tmp_path, monkeypatch):
    import os

    path = tmp_path / "gpu"
    target = tmp_path / "unrelated"
    target.write_text(f"{time.time_ns()} 123 456")
    monkeypatch.setenv("ELY_VRAM_SNAPSHOT", str(path))
    if os.name == "posix":
        path.symlink_to(target)
        assert hw.panel_vram() is None
        path.unlink()
        os.mkfifo(path)
        assert hw.panel_vram() is None
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ELY_VRAM_SNAPSHOT", "unrelated")
    assert hw.panel_vram() is None
    hw.command.assert_not_called()


AMD = '{"card1":{"VRAM Total Memory (B)":8589934592,"VRAM Total Used Memory (B)":1073741824},"card0":{"VRAM Total Memory (B)":4294967296,"VRAM Total Used Memory (B)":0}}'


@pytest.mark.parametrize(
    "mask,expected",
    [(None, (0, 4096)), ("1,0", (1024, 8192)), ("", None), ("-1", None), ("3", None)],
)
def test_amd_dashboard_and_detection_agree(monkeypatch, mask, expected):
    if mask is not None:
        monkeypatch.setenv("HIP_VISIBLE_DEVICES", mask)
    hw.command.side_effect = lambda exe, *args: AMD if exe == "rocm-smi" else ""
    assert hw.panel_vram() == expected
    devices = list(hw.devices(hw.command, "linux", 16000, 8000))
    if expected:
        assert devices[0].total_mb == expected[1]
        assert devices[0].free_mb == expected[1] - expected[0]
    else:
        assert not devices


def test_malformed_first_device_does_not_redirect_the_gauge(monkeypatch):
    hw.command.side_effect = lambda exe, *args: (
        AMD.replace("4294967296", "0") if exe == "rocm-smi" else ""
    )
    assert hw.panel_vram() is None
    monkeypatch.setenv("ROCR_VISIBLE_DEVICES", "1")
    assert hw.panel_vram() == (1024, 8192)
    monkeypatch.setenv("HIP_VISIBLE_DEVICES", "0")
    assert hw.panel_vram() is None


def test_nvidia_without_model_and_masked_device(monkeypatch):
    hw.command.side_effect = lambda exe, *args: "0,8192" if exe == "nvidia-smi" else AMD
    assert panel().status()["runtime"]["vram_free_mb"] == 8192
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "-1")
    assert hw.panel_vram() is None
