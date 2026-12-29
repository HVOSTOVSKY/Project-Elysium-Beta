"""Reject new lint findings and existing violations on edited files."""

from __future__ import annotations

import json
import subprocess
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASELINE = ROOT / "tests" / "ruff_baseline.json"


def compare(
    current: dict,
    baseline: dict,
    _changed: list[str],
    file_errors: list[dict] | None = None,
) -> list[str]:
    """Report baseline regressions and errors in changed files."""
    problems = []
    for code in sorted(set(current) | set(baseline)):
        before, now = baseline.get(code, 0), current.get(code, 0)
        if now > before:
            problems.append(f"{code}: {before} → {now}")
    for error in file_errors or []:
        where = error.get("location") or {}
        problems.append(
            f"{error.get('filename')}:"
            f"{where.get('row', '?')}:{where.get('column', '?')} "
            f"{error.get('code')}"
        )
    return problems


def changed(ref: str = "HEAD") -> list[str]:
    if not (ROOT / ".git").exists():
        return []

    def git(*args: str) -> list[str]:
        result = subprocess.run(
            ["git", *args, "-z"], cwd=ROOT, capture_output=True, text=True, check=True
        )
        return [line for line in result.stdout.split("\0") if line.strip()]

    return sorted(
        set(git("diff", "--name-only", ref))
        | set(git("ls-files", "--others", "--exclude-standard"))
    )


def main() -> int:
    report = subprocess.run(
        [
            "ruff",
            "check",
            "src",
            "plugins",
            "modules",
            "tools",
            "distribution",
            "tests",
            "install.py",
            "--output-format",
            "json",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    try:
        errors = json.loads(report.stdout)
    except json.JSONDecodeError:
        print(report.stdout + report.stderr)
        return 2
    if (
        not isinstance(errors, list)
        or report.returncode != int(bool(errors))
        or not all(
            isinstance(e, dict) and "code" in e and "filename" in e for e in errors
        )
    ):
        print(
            f"Ruff не завершил проверку (код {report.returncode}). {report.stderr[:500]}"
        )
        return 2
    current = Counter(error["code"] for error in errors)
    baseline = (
        json.loads(BASELINE.read_text(encoding="utf-8"))["codes"]
        if BASELINE.exists()
        else {}
    )
    modified = set(changed())
    modified_errors = [
        error
        for error in errors
        if (ROOT / error["filename"]).relative_to(ROOT).as_posix() in modified
    ]
    problems = compare(current, baseline, sorted(modified), modified_errors)
    print(
        "Ruff сейчас: "
        + ", ".join(f"{code}={count}" for code, count in sorted(current.items()))
    )
    if modified_errors:
        print(
            "Ошибки в изменённых файлах: "
            + ", ".join(error["code"] for error in modified_errors)
        )
    if problems:
        print("\n".join(problems))
        return 1
    print(
        f"Quality gate: долг не вырос; изменённых Python-файлов с ошибками нет "
        f"(всего {sum(current.values())})."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
