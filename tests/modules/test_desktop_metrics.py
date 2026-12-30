"""Hardware readings for the private Telegram panel."""

import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from modules.integrations.desktop import senses


def test_linux_readings_skip_process_and_volume_inventory(monkeypatch):
    if not sys.platform.startswith("linux"):
        pytest.skip("requires procfs")
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES", raising=False)
    run = Mock(side_effect=[OSError("no sensors"), "61, 87, 2560, 8192"])
    monkeypatch.setattr(senses, "_cpu_busy", lambda: 19)
    report = senses.Senses(run=run).resource_usage()
    assert report["cpu"] == 19 and report["ram"]["total_gb"] > 0
    assert report["cpu_temp"] is None
    assert report["gpu"]["busy"] == 87 and report["gpu"]["vram_gb"] == 2.5
    assert "top" not in report and "disks" not in report
    assert [c.args[0][0] for c in run.call_args_list] == ["sensors", "nvidia-smi"]

    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "-1")
    sensors_only = Mock(side_effect=OSError("no sensors"))
    assert senses.Senses(run=sensors_only).resource_usage()["gpu"] is None
    assert [c.args[0][0] for c in sensors_only.call_args_list] == ["sensors"]


def test_without_procfs_uses_optional_system_library(monkeypatch):
    gib = 1024**3
    metrics = SimpleNamespace(
        virtual_memory=lambda: SimpleNamespace(total=16 * gib, available=11 * gib),
        swap_memory=lambda: SimpleNamespace(used=gib // 2),
        cpu_percent=lambda interval: 26,
    )
    monkeypatch.setitem(sys.modules, "psutil", metrics)
    monkeypatch.setattr(senses, "_cpu_busy", Mock(side_effect=FileNotFoundError))
    run = Mock(side_effect=AssertionError("unexpected command"))
    report = senses.Senses(run=run).resource_usage()
    assert report["cpu"] == 26
    assert report["ram"] == {"total_gb": 16, "used_gb": 5, "swap_gb": 0.5}
    assert "26%" in senses.pc_words(report)
    monkeypatch.setitem(sys.modules, "psutil", None)
    with pytest.raises(OSError):
        senses.Senses(run=run).resource_usage()
