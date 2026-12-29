'Elysium'
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .metrics import compare_metrics
from .policy import clean, may_write

ELIZA = ("-c", "user.name=Элиза", "-c", "user.email=eliza@elysium.local")
OWNER = ()
READ_LIMIT = 60_000

def _git(cwd: Path, *args: str, check: bool = True, timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=check, timeout=timeout)

@dataclass
class Workspace:
    path: Path
    branch: str
    base: str
    baseline_metrics: dict = field(default_factory=dict)

    @classmethod
    def create(cls, repo: Path, root: Path, slug: str) -> Workspace:
        slug = re.sub(r"[^a-z0-9-]+", "-", slug.lower()).strip("-")[:40] or "idea"
        existing = set(_git(repo, "branch", "--list", "eliza/*", "--format=%(refname:short)").stdout.split())
        name, n = slug, 1
        while f"eliza/{name}" in existing or (root / name).exists():
            n += 1
            name = f"{slug}-{n}"
        root.mkdir(parents=True, exist_ok=True)
        base = _git(repo, "rev-parse", "HEAD").stdout.strip()
        _git(repo, "worktree", "add", "-q", "-b", f"eliza/{name}", str(root / name), base)
        workspace = cls(root / name, f"eliza/{name}", base)
        workspace.baseline_metrics = workspace.benchmarks().get("metrics", {})
        return workspace

    @classmethod
    def open(cls, path: Path, branch: str, base: str) -> Workspace:
        return cls(Path(path), branch, base)

    def _inside(self, rel: str) -> Path:
        norm = clean(rel)
        if not norm:
            raise ValueError("путь вне репозитория")
        return self.path / norm

    def read(self, rel: str) -> str:
        path = self._inside(rel)
        if not path.is_file():
            raise ValueError(f"нет файла {rel}")
        text = path.read_text(encoding="utf-8", errors="replace")
        return text if len(text) <= READ_LIMIT else text[:READ_LIMIT] + f"\n… (обрезано, всего {len(text)} знаков)"

    def search(self, pattern: str, where: str = "") -> str:
        args = ["grep", "-n", "-I", "--max-count=5", "-e", pattern]
        if where:
            args += ["--", clean(where) or "."]
        got = _git(self.path, *args, check=False, timeout=30).stdout
        lines = got.splitlines()
        return "\n".join(lines[:80]) + (f"\n… ещё {len(lines) - 80}" if len(lines) > 80 else "") or "ничего"

    def write(self, rel: str, content: str) -> str:
        why = may_write(rel)
        if why:
            raise ValueError(why)
        path = self._inside(rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return f"записано: {clean(rel)} ({len(content)} знаков)"

    def edit(self, rel: str, old: str, new: str) -> str:
        why = may_write(rel)
        if why:
            raise ValueError(why)
        text = self.read(rel)
        if text.count(old) != 1:
            raise ValueError(f"кусок для замены встречается {text.count(old)} раз — нужен ровно один")
        return self.write(rel, text.replace(old, new))

    def changed(self) -> list[str]:
        files = _git(self.path, "diff", "--name-only", self.base).stdout.split()
        files += [line[3:] for line in _git(self.path, "status", "--porcelain").stdout.splitlines()]
        return sorted(set(files))

    def diff(self) -> str:
        _git(self.path, "add", "-A", "-N")
        return _git(self.path, "diff", self.base).stdout

    def commit(self, message: str) -> str:
        _git(self.path, "add", "-A")
        if not _git(self.path, "status", "--porcelain").stdout.strip():
            return _git(self.path, "rev-parse", "HEAD").stdout.strip()
        _git(self.path, *ELIZA, "commit", "-q", "-m", message)
        return _git(self.path, "rev-parse", "HEAD").stdout.strip()

    def tests(self, timeout: int = 2400) -> dict:
        """Run affected test clusters in the proposal worktree."""
        try:
            run = subprocess.run([sys.executable, "tests/run.py", "--changed", self.base, "-j", "2"],
                                 cwd=self.path, capture_output=True, text=True, timeout=timeout)
            out, ok = run.stdout + run.stderr, run.returncode == 0
        except subprocess.TimeoutExpired:
            out, ok = f"тесты не уложились в {timeout // 60} мин", False
        last = next((x for x in reversed(out.splitlines()) if x.strip()), "")
        return {"ok": ok, "line": last[:300], "out": out[-6000:]}

    def benchmarks(self) -> dict:
        """Use an empty output directory for each run to avoid stale reports."""
        with tempfile.TemporaryDirectory(prefix="ely-eval-") as folder:
            return self._benchmarks(Path(folder))

    def _benchmarks(self, folder: Path) -> dict:
        required = ("task-02-recovery", "task-03-autonomy", "task-04-russian", "task-05-personality")
        tasks = (*required, "task-01-retention")
        ok = True
        lines, outputs, metrics = [], [], {}
        for task in tasks:
            out = ""
            try:
                run = subprocess.run([sys.executable, "evals/coding/run.py", task],
                                     cwd=self.path, capture_output=True, text=True, timeout=120,
                                     env={**os.environ, "ELY_EVAL_RESULTS": str(folder)})
                out = run.stdout + run.stderr
                passed = run.returncode == 0
                reports = list(folder.glob(f"{task}-*.json"))
                if len(reports) != 1 or reports[0].is_symlink():
                    raise ValueError("не получен единственный отчёт")
                row = json.loads(reports[0].read_text(encoding="utf-8"))
                values = row.get("metrics") if isinstance(row, dict) else None
                if (not isinstance(values, dict) or row.get("task") != task
                        or not isinstance(values.get("quality"), (int, float))
                        or not math.isfinite(values["quality"])):
                    raise ValueError("некорректные метрики")
                metrics[task] = values
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                out, passed = f"{out}\n{error}", False
            if task in required:
                ok = ok and passed
            score = next((line.strip() for line in out.splitlines() if line.startswith("ИТОГО")),
                         "нет итога")
            lines.append(f"{task}: {score}" + ("" if task in required else " (справочно)"))
            outputs.append(f"{task}\n{out[-1500:]}")
        return {"ok": ok, "line": "; ".join(lines), "out": "\n".join(outputs), "metrics": metrics}

    def ab_comparison(self, metrics: dict | None = None) -> dict:
        if metrics is None:
            metrics = self.benchmarks().get("metrics", {})
        return compare_metrics(self.baseline_metrics, metrics)

    def lint(self) -> dict:
        py = [f for f in self.changed() if f.endswith(".py") and (self.path / f).is_file()]
        if not py:
            return {"ok": True, "out": ""}
        run = subprocess.run([sys.executable, "-m", "ruff", "check", *py], cwd=self.path,
                             capture_output=True, text=True, timeout=120)
        return {"ok": run.returncode == 0, "out": (run.stdout + run.stderr)[-3000:]}

    def merge_into(self, repo: Path, message: str = "", *, checked_sha: str = '') -> dict:
        """Merge into the live repository or leave the tree clean on failure."""
        got = _git(repo, *OWNER, "merge", "--no-ff", "--no-edit", "-m", message or f"Принято: {self.branch}",
                   checked_sha or self.branch, check=False)
        if got.returncode == 0:
            return {"ok": True, "sha": _git(repo, "rev-parse", "HEAD").stdout.strip()}
        text = (got.stdout + got.stderr).strip()
        if _git(repo, "rev-parse", "-q", "--verify", "MERGE_HEAD", check=False).returncode == 0:
            _git(repo, "merge", "--abort", check=False)
            return {"ok": False, "error": "конфликт с живым кодом — слияние отменено: " + text[-400:]}
        return {"ok": False, "error": "слить не вышло (незакоммиченные правки в тех же файлах?): " + text[-400:]}

    def remove(self) -> None:
        """Remove the worktree while preserving the branch and its history."""
        repo = Path(_git(self.path, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()).parent
        _git(repo, "worktree", "remove", "--force", str(self.path), check=False)
