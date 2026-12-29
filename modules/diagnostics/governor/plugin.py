"""Report measured resources and defer heavy tasks under memory pressure."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from ely import hardware
from ely.i18n import pack, profile_locale
from ely.kernel import Context, Manifest, Plugin, hook, tool

HEAVY = re.compile(
    r"\b(make|cmake|ninja|cargo\s+build|go\s+build|npm\s+(ci|install|run\s+build)|"
    r"pip\s+install|docker\s+build|ffmpeg|blender|pytest\s+-n|"
    r"llama-server|python\s+.*train)",
    re.I,
)

ALL_CORES = re.compile(r"-j\s*\$\(nproc\)|-j\s*(1[6-9]|[2-9]\d)|--jobs\s*auto", re.I)


class GovernorPlugin(Plugin):
    manifest = Manifest(name="governor", version="0.1.0", provides=["hook:tool.pre"])

    def setup(self, ctx: Context) -> None:
        self.ctx = ctx
        self.log = ctx.log
        self.labels = pack(profile_locale(getattr(ctx, "cfg", None)))["resources"]

        self.min_free_mb = 3000
        self.warn_free_mb = 5000
        self.max_swap_mb = 6000

    def _pressure(self, reading):
        if "free_mb" not in reading:
            return ""
        if reading["free_mb"] < self.min_free_mb:
            return self.labels["low"].format(limit=self.min_free_mb, **reading)
        if (
            reading.get("swap_used_mb", 0) > self.max_swap_mb
            and reading["free_mb"] < self.warn_free_mb
        ):
            return self.labels["pressure"].format(**reading)
        return ""

    @hook("tool.pre", priority=5)
    def guard(self, ev) -> None:
        args = ev.get("args", {}) or {}
        command = str(args.get("command") or args.get("code") or "")
        if not command:
            return

        if ALL_CORES.search(command):
            ev.cancel(self.labels["parallel"])
            return
        if not HEAVY.search(command):
            return
        reading = self.memory()
        if warning := self._pressure(reading):
            ev.cancel(warning)
        elif "free_mb" in reading and reading["free_mb"] < self.warn_free_mb:
            self.log.warning(
                "governor: %d MiB available before heavy command", reading["free_mb"]
            )

    @tool("Inspect current system resources and utilization.")
    def resources(self) -> str:
        reading = self.memory()
        lines = []
        if "free_mb" in reading:
            lines.append(self.labels["ram"].format(**reading))
        if "swap_used_mb" in reading:
            lines.append(self.labels["swap"].format(**reading))
        if gpu := self.gpu():
            lines.append(gpu)
        usage = shutil.disk_usage(str(Path.home()))
        lines.append(
            self.labels["disk"].format(
                free=usage.free // hardware.MIB, total=usage.total // hardware.MIB
            )
        )
        if warning := self._pressure(reading):
            lines.append("⚠ " + warning)
        return "\n".join(lines)

    @staticmethod
    def memory() -> dict:
        return hardware.memory_status()

    @staticmethod
    def gpu() -> str:
        rows = hardware.nvidia_rows(
            "memory.used,memory.total,utilization.gpu,temperature.gpu", all_cards=True
        )
        result = []
        for index, row in enumerate(rows):
            fields = row.split(",")
            if len(fields) != 4 or not (pair := hardware.vram_pair(*fields[:2])):
                continue
            label = f"GPU {index}" if len(rows) > 1 else "GPU"
            readings = [f"{label}: {pair[0]}/{pair[1]} MiB"]
            if (util := hardware.sensor(fields[2], 100)) is not None:
                readings.append(f"{util}%")
            if (temp := hardware.sensor(fields[3], 150)) is not None:
                readings.append(f"{temp}°C")
            result.append(", ".join(readings))
        return "\n".join(result)
