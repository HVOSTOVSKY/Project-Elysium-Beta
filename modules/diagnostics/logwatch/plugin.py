"""Analyze the application's own diagnostic log."""

from __future__ import annotations

import json
import subprocess
from collections import Counter
from pathlib import Path

from ely.kernel import Context, Manifest, Plugin, tool

from .normalize import LEVELS, parse, template

SPIKE = 5

SPIKE_FLOOR = 3

TOP = 12

class LogwatchPlugin(Plugin):
    manifest = Manifest(name="logwatch", version="0.1.0",
                        provides=["tool:log_review", "tool:log_search"])

    def setup(self, ctx: Context) -> None:
        self.ctx = ctx
        self.log = ctx.log
        raw = dict(getattr(ctx.cfg, "logwatch", None) or {})
        self.unit = str(raw.get("unit", "elysium"))
        self.enabled = bool(raw.get("enabled", True))

        self.statefile: Path = ctx.cfg.paths.home / "logwatch-last.json"

    def health(self) -> tuple[bool, str]:
        if not self.enabled:
            return True, "выключен"
        ok, _ = self._read("10 min ago")
        return ok, "журнал читается" if ok else "journalctl недоступен"

    def _read(self, since: str) -> tuple[bool, list[str]]:

        try:
            done = subprocess.run(
                ["journalctl", "--user", "-u", self.unit,
                 "--since", since, "--no-pager"],
                capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.SubprocessError) as error:
            self.log.warning("журнал не прочитан: %s", error)
            return False, []
        if done.returncode != 0:
            self.log.warning("journalctl вернул %s: %s",
                             done.returncode, (done.stderr or "")[:200])
            return False, []
        return True, done.stdout.splitlines()

    def _counts(self, since: str) -> tuple[bool, Counter, dict]:
        """Count patterns and retain an example from the selected period."""
        ok, lines = self._read(since)
        counts: Counter = Counter()
        samples: dict[str, str] = {}
        for line in lines:
            row = parse(line)
            if row is None or row["level"] not in LEVELS:
                continue
            key = template(row["text"])
            if not key:
                continue
            counts[key] += 1
            samples.setdefault(key, row["text"][:300])
        return ok, counts, samples

    def _remembered(self) -> dict:
        try:
            return json.loads(self.statefile.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _remember(self, counts: Counter) -> None:
        try:
            self.statefile.write_text(
                json.dumps(dict(counts), ensure_ascii=False, indent=1),
                encoding="utf-8")
        except OSError as error:
            self.log.warning("состояние logwatch не сохранено: %s", error)

    def review(self, since: str = "1 day ago", remember: bool = True) -> str:
        """Report new and increasingly frequent issues, or return an empty string."""
        ok, counts, samples = self._counts(since)
        if not ok:
            return ("Журнал прочитать не удалось — отчёт не построен. Это "
                    "не «всё спокойно», это отсутствие данных.")
        before = self._remembered()
        fresh, spikes = [], []
        for key, now in counts.most_common():
            was = int(before.get(key, 0))
            if was == 0:
                fresh.append((key, now, samples.get(key, key)))
            elif now >= max(SPIKE_FLOOR, was * SPIKE):
                spikes.append((key, now, was, samples.get(key, key)))
        if remember:
            self._remember(counts)
        if not fresh and not spikes:

            return ""

        lines = []
        if fresh:
            lines.append(f"Новое в журнале ({len(fresh)}):")
            for _key, now, sample in fresh[:TOP]:
                lines.append(f"  {now}× {sample}")
            if len(fresh) > TOP:
                lines.append(f"  …и ещё {len(fresh) - TOP}")
        if spikes:
            lines.append(f"\nУчастилось ({len(spikes)}):")
            for _key, now, was, sample in spikes[:TOP]:
                lines.append(f"  {was}× → {now}× {sample}")
        return "\n".join(lines)

    @tool("Review recent logged incidents since the specified time.")
    def log_review(self, since: str = "1 day ago") -> str:

        report = self.review(since, remember=False)
        return report or f"За период «{since}» нового в журнале нет."

    @tool("Search recent logs for a specific string. Redact sensitive values in summaries.")
    def log_search(self, needle: str, since: str = "1 day ago",
                   limit: int = 20) -> str:
        needle = str(needle or "").strip()
        if len(needle) < 3:
            return "нужна подстрока хотя бы из трёх символов"
        ok, lines = self._read(since)
        if not ok:
            return "журнал прочитать не удалось"
        hit = [line for line in lines if needle.lower() in line.lower()]
        if not hit:
            return f"«{needle}» за период «{since}» не встречается"
        shown = hit[-max(1, min(int(limit or 20), 50)):]
        head = f"Найдено {len(hit)}, показываю последние {len(shown)}:\n"
        return head + "\n".join(line[-300:] for line in shown)
