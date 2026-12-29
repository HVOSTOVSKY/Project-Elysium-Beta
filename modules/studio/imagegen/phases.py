"""Load, use and release each component before entering the next generation phase."""
from __future__ import annotations

import gc
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ely.core import quiet

from .budget import afford_ram, ram_available

_log = logging.getLogger("ely.imagegen.phases")

@dataclass
class Phase:
    """Describe what to load in a phase, its size and the work to perform."""
    name: str
    size_gb: float
    load: Callable[[], Any]
    use: Callable[[Any], Any]

@dataclass
class Report:
    ok: bool = False
    reason: str = ""
    results: dict[str, Any] = field(default_factory=dict)
    trace: list[str] = field(default_factory=list)

    def __bool__(self) -> bool:
        return self.ok

def release(*objects: Any, log: Callable[[str], None] | None = None) -> float:

    before = ram_available()
    del objects
    gc.collect()

    try:
        import torch
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
            torch.cuda.synchronize()
    except Exception as fault:                                    # noqa: S110, BLE001
        quiet.warn(_log, "phases.release: %s", fault)
    try:
        import comfy.model_management as mm
        mm.unload_all_models()
        mm.soft_empty_cache()
    except Exception as fault:                                    # noqa: S110, BLE001
        quiet.warn(_log, "phases.release: %s", fault)
    gc.collect()
    freed = ram_available() - before
    if log:
        log(f"освобождено {freed:+.1f} ГБ, доступно {ram_available():.1f}")
    return freed

def run(phases: list[Phase], log: Callable[[str], None] | None = None) -> Report:

    report = Report()
    say = log or (lambda text: None)
    carried: Any = None

    for phase in phases:
        verdict = afford_ram(phase.size_gb, phase.name)
        report.trace.append(f"{phase.name}: {verdict.reason}")
        if not verdict:
            report.reason = verdict.reason
            say(f"фаза «{phase.name}» отменена: {verdict.reason}")
            return report
        say(f"фаза «{phase.name}»: {verdict.reason}")

        loaded = None
        try:
            loaded = phase.load()
            carried = phase.use(loaded)
            report.results[phase.name] = carried
        except Exception as error:
            report.reason = f"фаза «{phase.name}» упала: {type(error).__name__}: {error}"
            say(report.reason)
            return report
        finally:

            release(loaded, log=say)

    report.ok = True
    report.reason = "все фазы пройдены"
    return report
