"""Local, read-only hardware probes. Memory values and budgets are in MiB."""

import ctypes
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

MIB = 1024**2


@dataclass(frozen=True)
class Device:
    backend: str
    name: str
    total_mb: int
    free_mb: int


@dataclass(frozen=True)
class Plan:
    device: Device
    ram_mb: int
    vram_mb: int
    context: int
    threads: int
    batch: int

    def offload(self, model_mb, layers):
        if not self.vram_mb or model_mb <= 0 or layers <= 0:
            return 0
        return min(layers, int(layers * self.vram_mb / (model_mb * 1.15)))


def command(executable, *args):
    path = shutil.which(executable)
    if not path:
        return ""
    try:
        result = subprocess.run(
            [path, *args], capture_output=True, timeout=3, stdin=subprocess.DEVNULL
        )
        return result.stdout.decode(errors="replace") if result.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def memory():
    try:
        if sys.platform == "win32":

            class Status(ctypes.Structure):
                _fields_ = [
                    ("length", ctypes.c_uint32),
                    ("load", ctypes.c_uint32),
                    ("total", ctypes.c_uint64),
                    ("free", ctypes.c_uint64),
                    ("rest", ctypes.c_uint64 * 5),
                ]

            status = Status()
            status.length = ctypes.sizeof(status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return status.total // MIB, status.free // MIB
            return 0, 0
        if sys.platform == "darwin":
            total = int(command("sysctl", "-n", "hw.memsize")) // MIB
            report = command("vm_stat")
            page = re.search(r"page size of (\d+)", report)
            if not page or not re.search(r"Pages free:\s+\d+", report):
                return 0, 0
            pages = sum(
                int(x)
                for x in re.findall(
                    r"Pages (?:free|inactive|speculative):\s+(\d+)", report
                )
            )
            return total, min(total, pages * int(page[1]) // MIB)
        data = Path("/proc/meminfo").read_text()
        totals = {
            k: int(v) // 1024
            for k, v in re.findall(r"^(MemTotal|MemAvailable):\s+(\d+)", data, re.M)
        }
        total, free = totals["MemTotal"], totals["MemAvailable"]
        group = Path("/sys/fs/cgroup")
        limit = group / "memory.max"
        if limit.is_file() and (value := limit.read_text().strip()).isdecimal():
            used = int((group / "memory.current").read_text())
            total = min(total, int(value) // MIB)
            free = min(free, max(0, int(value) - used) // MIB)
        return total, min(free, total)
    except (OSError, KeyError, ValueError, AttributeError):
        return 0, 0


def memory_status():
    """Return measured memory counters only. Swap is optional."""
    total, free = memory()
    info = {"total_mb": total, "free_mb": free} if total else {}
    if sys.platform.startswith("linux"):
        try:
            swap = {
                k: int(v) // 1024
                for k, v in re.findall(
                    r"^(SwapTotal|SwapFree):\s+(\d+)",
                    Path("/proc/meminfo").read_text(),
                    re.M,
                )
            }
            if 0 <= swap["SwapFree"] <= swap["SwapTotal"]:
                info.update(
                    swap_total_mb=swap["SwapTotal"],
                    swap_used_mb=swap["SwapTotal"] - swap["SwapFree"],
                )
        except (OSError, KeyError, ValueError):
            pass
    return info


def nvidia_rows(fields, *, run=None, all_cards=False):
    """Read CSV rows. A disabled or unsupported CUDA target has no compute budget."""
    args = ["nvidia-smi", "--query-gpu=" + fields, "--format=csv,noheader,nounits"]
    visible = os.environ.get("CUDA_VISIBLE_DEVICES")
    if visible is not None and not all_cards:
        first = visible.split(",", 1)[0].strip()
        if not re.fullmatch(r"[0-9]+|GPU-[a-fA-F0-9]+(?:-[a-fA-F0-9]+)*", first):
            return []
        args.append("--id=" + first)
    return (run or command)(*args).strip().splitlines()


def vram_pair(used, total):
    try:
        used, total = int(used), int(total)
    except ValueError:
        return None
    if total > 0 and 0 <= used <= total:
        return used, total
    return None


def nvidia_memory():
    """Use one card's memory, never the sum or an unrelated fallback card."""
    rows = nvidia_rows("memory.used,memory.total")
    if rows and len(fields := rows[0].split(",")) == 2:
        return vram_pair(*fields)
    return None


def nvidia_free_mb():
    pair = nvidia_memory()
    return pair[1] - pair[0] if pair else None


def sensor(raw, maximum):
    try:
        value = float(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    if 0 <= value <= maximum:
        return int(value) if value.is_integer() else value
    return None


def _rocm_cards(run):
    """Keep the first visible slot even when that device has no valid readings."""
    try:
        cards = json.loads(run("rocm-smi", "--showmeminfo", "vram", "--json"))
    except (ValueError, RecursionError):
        return
    if not isinstance(cards, dict):
        return
    masks = [
        os.environ[key]
        for key in ("ROCR_VISIBLE_DEVICES", "HIP_VISIBLE_DEVICES")
        if key in os.environ
    ]
    if len(masks) > 1:
        # HIP ordinals can be relative to ROCR. Do not guess the physical device.
        return
    if masks:
        ids = [part.strip() for part in masks[0].split(",")]
        if not all(re.fullmatch(r"[0-9]{1,6}", part) for part in ids):
            return
        names = list(dict.fromkeys("card" + str(int(part)) for part in ids))
    else:
        names = sorted(
            (k for k in cards if re.fullmatch(r"card[0-9]{1,6}", k)),
            key=lambda k: int(k[4:]),
        )
    for name in names:
        card = cards.get(name)
        device = None
        if isinstance(card, dict):
            size = str(card.get("VRAM Total Memory (B)"))
            used = str(card.get("VRAM Total Used Memory (B)"))
            if (
                re.fullmatch(r"[0-9]{1,19}", size)
                and re.fullmatch(r"[0-9]{1,19}", used)
                and int(size) >= MIB
                and int(used) <= int(size)
            ):
                device = Device(
                    "rocm", name, int(size) // MIB, (int(size) - int(used)) // MIB
                )
        yield device


def _snapshot(path):
    """Read only a short, recent host sample from a read-only mount."""
    try:
        source = Path(path)
        if not source.is_absolute() or not stat.S_ISREG(source.lstat().st_mode):
            return None
        flags = (
            os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        )
        fd = os.open(source, flags)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return None
            data = os.read(fd, 97)
        finally:
            os.close(fd)
        if not re.fullmatch(rb"[0-9]{1,20} [0-9]{1,10} [0-9]{1,10}\n?", data):
            return None
        stamp, used, total = map(int, data.split())
        if 0 <= time.time_ns() - stamp <= 8_000_000_000:
            return vram_pair(used, total)
    except (OSError, ValueError):
        pass
    return None


def panel_vram(model=None):
    """Display-only reading. Do not use the host snapshot to admit model jobs."""
    if "ELY_VRAM_SNAPSHOT" in os.environ:
        return _snapshot(os.environ["ELY_VRAM_SNAPSHOT"])
    explicit_amd = (
        "HIP_VISIBLE_DEVICES" in os.environ or "ROCR_VISIBLE_DEVICES" in os.environ
    )
    if not explicit_amd or "CUDA_VISIBLE_DEVICES" in os.environ:
        read = getattr(model, "vram_mb", None)
        pair = read() if callable(read) else nvidia_memory()
        if pair is not None or "CUDA_VISIBLE_DEVICES" in os.environ:
            return pair
    card = next(_rocm_cards(command), None)
    if card is not None:
        return card.total_mb - card.free_mb, card.total_mb
    return None


def devices(run, system, total, free):
    if system == "darwin":
        if platform.machine().lower() in {"arm64", "aarch64"}:
            yield Device("metal", "Apple Silicon", total, free)
        elif "Metal" in run("system_profiler", "SPDisplaysDataType"):
            yield Device("metal", "Metal", 0, 0)
    for row in nvidia_rows("name,memory.total,memory.free", run=run):
        try:
            name, size, available = row.rsplit(",", 2)
            if name.strip() and int(size) > 0 and 0 <= int(available) <= int(size):
                yield Device("cuda", name.strip(), int(size), int(available))
        except ValueError:
            continue
    yield from (card for card in _rocm_cards(run) if card is not None)
    for block in re.split(r"(?m)^\s*GPU\d+:", run("vulkaninfo", "--summary"))[1:]:
        label = re.search(r"deviceName\s*=\s*([^\n]+)", block)
        if label and "DEVICE_TYPE_CPU" not in block and "llvmpipe" not in block.lower():
            yield Device("vulkan", label[1].strip(), 0, 0)


def plan(total, free, available):
    cpu = Device("cpu", platform.machine() or "CPU", 0, 0)
    ram = max(0, int(min(total, free) * 0.74))
    suitable = [d for d in available if d.free_mb >= 768 or d.total_mb == 0]
    gpu = max(suitable, key=lambda d: (d.free_mb, d.backend != "vulkan"), default=cpu)
    budget = max(0, min(int(gpu.free_mb * 0.8), gpu.free_mb - 512))
    if gpu.backend == "metal":
        budget = min(budget, int(ram * 0.65))
        ram -= budget
    work = max(ram, budget)
    ctx = next(
        (
            c
            for m, c in [(24576, 32768), (12000, 16384), (5000, 8192), (2500, 4096)]
            if work >= m
        ),
        2048,
    )
    threads = max(1, min((os.cpu_count() or 2) - 1, 16, max(1, ram // 384)))
    return Plan(gpu, ram, budget, ctx, threads, min(512, ctx // 32))


def detect():
    total, free = memory()
    return plan(total, free, list(devices(command, sys.platform, total, free)))


if __name__ == "__main__":
    print(json.dumps(asdict(detect()), indent=2))
