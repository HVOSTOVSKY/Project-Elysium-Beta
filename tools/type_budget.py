"""Track type diagnostics per source file and reject increases."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUDGET = ROOT / "tools" / "type_budget.json"
TARGETS = ("src/ely", "plugins", "modules")
LINE = re.compile(r"^(?P<file>.+?\.py):\d+(?::\d+)?: error:")


def measure() -> Counter[str]:
    """Count findings by file, returning an empty Counter for a clean run."""

    tracked = None
    if (ROOT / ".git").exists():
        listing = subprocess.run(
            ["git", "ls-files", "--cached", "--", *TARGETS],
            capture_output=True,
            text=True,
            cwd=ROOT,
            check=True,
        )
        tracked = set(listing.stdout.splitlines())
    aliases = [
        p.as_posix()
        for p in (ROOT / "plugins").glob("*")
        if p.is_symlink() and p.resolve().is_relative_to((ROOT / "modules").resolve())
    ]
    exclude = [
        flag
        for alias in aliases
        for flag in (
            "--exclude",
            "^" + re.escape(Path(alias).relative_to(ROOT).as_posix()) + "/",
        )
    ]
    run = subprocess.run(
        [
            sys.executable,
            "-m",
            "mypy",
            *TARGETS,
            "--no-incremental",
            "--cache-dir",
            os.devnull,
            *exclude,
        ],
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    diagnostics = [
        match.group("file")
        for line in run.stdout.splitlines()
        if (match := LINE.match(line))
    ]

    valid = (run.returncode == 0 and not diagnostics and "Success" in run.stdout) or (
        run.returncode == 1 and bool(diagnostics)
    )
    if not valid:
        detail = (run.stdout + "\n" + run.stderr).strip()[:600]
        raise RuntimeError(f"mypy не отработал (код {run.returncode}): {detail}")
    found: Counter[str] = Counter(
        Path(name).as_posix()
        for name in diagnostics
        if tracked is None or Path(name).as_posix() in tracked
    )
    return found


def load() -> dict:
    if not BUDGET.exists():
        return {"итого": 0, "файлы": {}}
    return json.loads(BUDGET.read_text(encoding="utf-8"))


def compare(found: Counter[str], budget: dict) -> tuple[list[str], list[str]]:
    """Separate regressions from improvements against the baseline."""
    limits = budget.get("файлы", {})
    grown = [
        f"{name}: было {limits.get(name, 0)}, стало {count}"
        for name, count in sorted(found.items())
        if count > limits.get(name, 0)
    ]
    dropped = [
        f"{name}: было {was}, стало {found.get(name, 0)}"
        for name, was in sorted(limits.items())
        if found.get(name, 0) < was
    ]
    return grown, dropped


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--lower", action="store_true", help="опустить потолок до нынешнего долга"
    )
    args = parser.parse_args()

    found = measure()
    total = sum(found.values())
    budget = load()
    grown, dropped = compare(found, budget)

    print(f"долг по типам: {total} (потолок {budget.get('итого', 0)})")
    if grown:
        print("\nВЫРОСЛО — это и есть повод остановиться:")
        for line in grown:
            print(f"  ✗ {line}")
    if dropped:
        print("\nУбыло:")
        for line in dropped:
            print(f"  ✓ {line}")

    if grown:
        print("\nПочини выросшее; --lower разрешён только без роста по файлам.")
        return 1
    if args.lower:
        BUDGET.write_text(
            json.dumps(
                {"итого": total, "файлы": dict(sorted(found.items()))},
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        print(f"\nпотолок опущен до {total}")
        return 0
    if dropped:
        print(
            "\nДолг уменьшился — опусти потолок: python3 tools/type_budget.py --lower"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
