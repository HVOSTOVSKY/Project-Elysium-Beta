"""Decline a generation before it exhausts available memory."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from ely import hardware
from ely.core import quiet

_log = logging.getLogger("ely.imagegen.budget")

RAM_RESERVE_GB = 3.0
VRAM_RESERVE_GB = 0.6

DYNAMIC_HEADROOM = 768 * 1024**2

def meminfo() -> dict[str, float]:
    """Read memory statistics in GB from /proc/meminfo."""
    out: dict[str, float] = {}
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            key, _, value = line.partition(":")
            parts = value.strip().split()
            if parts and parts[0].isdigit():
                out[key] = int(parts[0]) * 1024 / 2**30
    except OSError:
        pass
    return out

def ram_available() -> float:
    """Use the same OS and cgroup limits as the model planner, in GiB."""
    return hardware.memory()[1] / 1024

def vram_free() -> float:
    """Diagnostic only. Return available GiB, or -1.0 if CUDA cannot report it."""
    try:
        import torch
        if not torch.cuda.is_available():
            return -1.0
        free, _total = torch.cuda.mem_get_info()
        return free / 2**30
    except Exception as fault:                                    # noqa: BLE001
        quiet.warn(_log, "budget.vram_free: %s", fault)
        return -1.0

@dataclass
class Verdict:
    ok: bool
    reason: str = ""
    slow: bool = False

    def __bool__(self) -> bool:
        return self.ok

def swap_free() -> float:
    return meminfo().get("SwapFree", 0.0)

def file_gb(path: str | Path) -> float:
    try:
        return Path(path).stat().st_size / 2**30
    except OSError:
        return 0.0

def afford_ram(need_gb: float, what: str = "модель",
               reserve: float = RAM_RESERVE_GB,
               allow_swap: bool = False,
               freeing_gb: float = 0.0) -> Verdict:

    free = ram_available() + max(0.0, freeing_gb)
    if need_gb + reserve <= free:
        return Verdict(True, f"{what}: нужно {need_gb:.1f} ГБ, свободно {free:.1f}")

    with_swap = free + swap_free()
    if need_gb + reserve <= with_swap:
        message = (f"{what} ({need_gb:.1f} ГБ) не помещается в {free:.1f} ГБ "
                   f"памяти и уйдёт в своп. Влезет, но каждый шаг сэмплинга "
                   f"читает все веса — секунда станет минутой. "
                   f"Полегче вариант был бы быстрее")
        return Verdict(allow_swap, message, slow=True)

    return Verdict(False,
                   f"не хватает даже со свопом под {what}: нужно {need_gb:.1f} ГБ, "
                   f"памяти {free:.1f}, свопа {swap_free():.1f}")

def plan_phases(parts: dict[str, float], allow_swap: bool = False,
                freeing_gb: float = 0.0) -> Verdict:

    if not parts:
        return Verdict(False, "нечего считать")
    free = ram_available() + max(0.0, freeing_gb)
    heaviest = max(parts.items(), key=lambda kv: kv[1])
    total = sum(parts.values())
    worst = afford_ram(heaviest[1], heaviest[0], allow_swap=allow_swap,
                       freeing_gb=freeing_gb)
    note = (f"фазы по очереди: {', '.join(f'{k} {v:.1f}' for k, v in parts.items())}; "
            f"пик {heaviest[1]:.1f} ГБ из {free:.1f} доступных")
    if not worst.ok:
        return Verdict(False, f"{note}. {worst.reason}", slow=worst.slow)
    if worst.slow:
        return Verdict(True, f"{note}. {worst.reason}", slow=True)
    if total + RAM_RESERVE_GB <= free:
        return Verdict(True, note + ". Влезают и разом, но грузим всё равно по фазам")
    return Verdict(True, note + f". Разом ({total:.1f} ГБ) НЕ влезли бы — "
                                f"освобождать между фазами обязательно")
