"""Model supervision, speech, rendering and telemetry must agree on device readings."""

import logging
import subprocess
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from ely import hardware
from modules.diagnostics.governor.plugin import GovernorPlugin
from modules.diagnostics.watchdog.plugin import WatchdogPlugin
from modules.studio.comfyui.plugin import ComfyPlugin
from plugins.models.plugin import ModelsPlugin
from plugins.tts import cosyvoice


@pytest.fixture
def smi(monkeypatch):
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES", raising=False)
    monkeypatch.setattr(hardware.shutil, "which", lambda name: name)
    call = Mock()
    monkeypatch.setattr(subprocess, "run", call)

    def respond(text="", code=0, *, fault=None):
        def run(args, **kw):
            if fault:
                raise fault
            return SimpleNamespace(
                stdout=text if kw.get("text") else text.encode(), returncode=code
            )

        call.side_effect = run
        return call

    return respond


READERS = [
    ModelsPlugin.vram_mb,
    ModelsPlugin.free_vram_mb,
    ComfyPlugin._free_vram_mb,
    cosyvoice.free_vram_mb,
]


@pytest.mark.parametrize("reader", READERS)
@pytest.mark.parametrize(
    "output,status",
    [
        ("NVIDIA-SMI could not contact driver", 9),
        ("12, 4242", 1),
        ("", 0),
        ("N/A, 12288", 0),
        ("100, 50", 0),
        ("0, 0", 0),
        ("-1, 8192", 0),
        ("[Not Supported], 8192\n500, 16000", 0),
    ],
)
def test_absent_sensor_yields_unknown_without_diagnostic_text(
    reader, output, status, smi, caplog
):
    smi(output, status)
    with caplog.at_level(logging.WARNING):
        assert reader() is None
    assert not caplog.records


@pytest.mark.parametrize("reader", READERS)
@pytest.mark.parametrize(
    "fault", [FileNotFoundError(), subprocess.TimeoutExpired("nvidia-smi", 3)]
)
def test_unavailable_probe_has_bounded_wait(reader, fault, smi, caplog):
    call = smi(fault=fault)
    assert reader() is None
    assert call.call_count == 1 and 0 < call.call_args.kwargs["timeout"] <= 3
    assert not caplog.records


def test_vram_is_per_device_and_fresh(smi):
    smi(" 2048, 8192\n0, 65536\n")
    assert ModelsPlugin.vram_mb() == (2048, 8192)
    assert {read() for read in READERS[1:]} == {6144}
    smi("8192,8192")
    assert {read() for read in READERS[1:]} == {0}


@pytest.mark.parametrize("value", ["", "-1", "bad", "-h", "MIG-unresolved"])
def test_disabled_or_unknown_mask_never_probes_an_unrelated_device(
    monkeypatch, smi, value
):
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", value)
    call = smi("0, 8192")
    for read in READERS:
        assert read() is None
    assert not call.called


@pytest.mark.parametrize(
    "value,first", [("2,0", "2"), ("GPU-12345678", "GPU-12345678")]
)
def test_explicit_device_query(monkeypatch, smi, value, first):
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", value)
    call = smi("2048, 12288")
    assert cosyvoice.free_vram_mb() == 10240
    assert "--id=" + first in call.call_args.args[0]

    def devices(command, *args):
        if command == "nvidia-smi":
            assert "--id=" + first in args
            return "GPU A, 12288, 10240"
        return ""

    assert list(hardware.devices(devices, "linux", 1, 1))[0].free_mb == 10240


def test_monitor_checks_hottest_card_even_when_compute_is_disabled(monkeypatch, smi):
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "-1")
    smi("N/A\n55\n91\nNaN\n999\n")
    assert WatchdogPlugin._gpu_temp() == 91
    smi("61", 1)
    assert WatchdogPlugin._gpu_temp() is None


def test_diagnostic_does_not_present_driver_errors_as_telemetry(smi):
    smi("512, 8192, 24, 52", 1)
    assert not GovernorPlugin.gpu()
    smi("512, 8192, 24, 52\n40, 4096, 100, 89\n")
    report = GovernorPlugin.gpu()
    assert "512/8192" in report and "40/4096" in report and "89°" in report
    smi("512, 8192, N/A, [Not Supported]")
    report = GovernorPlugin.gpu()
    assert "512/8192" in report and "N/A" not in report and "Supported" not in report


def test_non_linux_counters_do_not_claim_99999_mib(monkeypatch, smi):
    smi("", 1)
    monkeypatch.setattr(hardware, "memory", lambda: (16000, 1800))
    governor = GovernorPlugin()
    governor.setup(SimpleNamespace(log=Mock()))
    monkeypatch.setattr(hardware.sys, "platform", "darwin")
    assert governor.memory()["free_mb"] == 1800
    assert WatchdogPlugin().measure()["ram_free"] == 1800
    event = Mock()
    event.get.return_value = {"command": "cargo build"}
    governor.guard(event)
    event.cancel.assert_called_once()
    monkeypatch.setattr(hardware, "memory", lambda: (0, 0))
    event.cancel.reset_mock()
    governor.guard(event)
    assert not event.cancel.called
    assert "99999" not in governor.resources()
    assert "ram_free" not in WatchdogPlugin().measure()


@pytest.mark.parametrize(
    "locale,label",
    [("ru", "свободно"), ("en", "available"), ("ja", "空き"), ("zh", "可用")],
)
def test_resource_warning_matches_profile_and_values(monkeypatch, smi, locale, label):
    smi("3072, 4096, 65, 77")
    governor = GovernorPlugin()
    governor.setup(SimpleNamespace(cfg=SimpleNamespace(locale=locale), log=Mock()))
    monkeypatch.setattr(
        hardware, "memory_status", lambda: {"total_mb": 8000, "free_mb": 1550}
    )
    report = governor.resources()
    assert label in report and "1550" in report and "3072/4096" in report
    assert "Swap" not in report
    ev = Mock()
    ev.get.return_value = {"command": "cargo build"}
    governor.guard(ev)
    message = ev.cancel.call_args.args[0]
    assert label in message and "1550" in message and "3000" in message
    monkeypatch.setattr(
        hardware,
        "memory_status",
        lambda: {
            "total_mb": 8000,
            "free_mb": 4410,
            "swap_used_mb": 6312,
            "swap_total_mb": 8096,
        },
    )
    ev.cancel.reset_mock()
    governor.guard(ev)
    message = ev.cancel.call_args.args[0]
    assert "4410" in message and "6312" in message


def test_missing_macos_statistics_are_not_zero_free_memory(monkeypatch):
    monkeypatch.setattr(hardware.sys, "platform", "darwin")
    monkeypatch.setattr(
        hardware,
        "command",
        lambda name, *args: str(16 * 1024**3) if name == "sysctl" else "",
    )
    assert "free_mb" not in hardware.memory_status()


def test_disabled_gpu_not_in_desktop_readings(monkeypatch):
    from modules.integrations.desktop import senses

    if not hardware.sys.platform.startswith("linux"):
        pytest.skip("requires procfs")
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "-1")
    monkeypatch.setattr(senses, "_cpu_busy", lambda: 19)
    run = Mock(side_effect=[OSError(), "55, 77, 128, 8192"])
    assert not senses.Senses(run=run).resource_usage().get("gpu")
    assert run.call_count == 1


def test_partial_desktop_readings_show_known_data_only(monkeypatch):
    from modules.integrations.desktop import senses

    if not hardware.sys.platform.startswith("linux"):
        pytest.skip("requires procfs")
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "1")
    monkeypatch.setattr(senses, "_cpu_busy", lambda: 19)
    run = Mock(side_effect=[OSError(), "N/A, 101, 2048, 12288"])
    info = senses.Senses(run=run).resource_usage()
    assert "--id=1" in run.call_args.args[0]
    assert info["gpu"]["vram_gb"] == 2 and info["gpu"]["vram_total_gb"] == 12
    assert info["gpu"].get("temp") is None and info["gpu"].get("busy") is None
    assert "None" not in senses.pc_words(info)


def test_windows_memory_api_flows_to_governor_and_watchdog(monkeypatch, smi):
    def read(address):
        values = address._obj
        assert values.length == hardware.ctypes.sizeof(values)
        values.total = 32768 * hardware.MIB
        values.free = 4670 * hardware.MIB
        return 1

    smi("", 1)
    monkeypatch.setattr(hardware.sys, "platform", "win32")
    kernel = SimpleNamespace(GlobalMemoryStatusEx=read)
    monkeypatch.setattr(
        hardware.ctypes, "windll", SimpleNamespace(kernel32=kernel), raising=False
    )
    assert GovernorPlugin.memory() == {"free_mb": 4670, "total_mb": 32768}
    assert WatchdogPlugin().measure()["ram_free"] == 4670


def test_macos_memory_uses_machine_page_size(monkeypatch):
    monkeypatch.setattr(hardware.sys, "platform", "darwin")
    report = "Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages free: 65536.\nPages inactive: 32768.\nPages speculative: 16384.\nPages wired down: 65536."
    monkeypatch.setattr(
        hardware,
        "command",
        lambda name, *args: str(16 * 1024**3) if name == "sysctl" else report,
    )
    assert GovernorPlugin.memory() == {"free_mb": 1792, "total_mb": 16384}


def test_linux_pressure_uses_cgroup_and_swap_together(monkeypatch, smi):
    smi("", 1)
    monkeypatch.setattr(hardware.sys, "platform", "linux")
    files = {
        "meminfo": "MemTotal: 33554432 kB\nMemAvailable: 16777216 kB\nSwapTotal: 8388608 kB\nSwapFree: 1048576 kB\n",
        "memory.max": str(8096 * hardware.MIB),
        "memory.current": str(6550 * hardware.MIB),
    }
    monkeypatch.setattr(hardware.Path, "read_text", lambda path: files[path.name])
    monkeypatch.setattr(hardware.Path, "is_file", lambda path: path.name in files)
    info = WatchdogPlugin().measure()
    assert info["ram_free"] == 1546 and info["swap_used"] == 7168
    assert info["memory_pressure"] == 1
    assert GovernorPlugin.memory()["total_mb"] == 8096


def test_fractional_temperature(smi):
    smi("51.44\n48.02\nnan\ninf\n")
    assert WatchdogPlugin._gpu_temp() == 51.44
    smi("100,200,5,51.44")
    assert "51.44°C" in GovernorPlugin.gpu()


def test_original_gpu_imports_share_device_visibility(monkeypatch, smi):
    from ely import gpu
    from ely.gpu import nvidia_free_mb, nvidia_memory, nvidia_rows, sensor

    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "2,0")
    calls = smi("512, 2048\n0, 16384")
    assert nvidia_memory() == (512, 2048)
    assert nvidia_free_mb() == 1536
    assert all("--id=2" in call.args[0] for call in calls.call_args_list)
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "-1")
    calls.reset_mock()
    assert nvidia_free_mb() is None
    calls.assert_not_called()
    calls = smi("51.5\nN/A")
    assert [
        sensor(row, 150) for row in nvidia_rows("temperature.gpu", all_cards=True)
    ] == [51.5, None]
    assert not any(arg.startswith("--id=") for arg in calls.call_args.args[0])
    assert gpu.command is hardware.command
    assert gpu.vram_pair("15", "12") is None
