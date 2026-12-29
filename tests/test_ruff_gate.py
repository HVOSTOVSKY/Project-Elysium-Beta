"""Verify per-file and aggregate lint limits."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tools.ruff_gate import compare


def test_debt_may_only_decrease() -> None:
    baseline = {"I001": 2, "F841": 1}
    assert compare({"I001": 1, "F841": 0}, baseline, []) == []
    assert compare({"I001": 2, "F841": 1}, baseline, []) == []
    assert compare({"I001": 3, "F841": 0}, baseline, []) == ["I001: 2 → 3"]


def test_changed_files_cannot_hide_errors_behind_total_decrease() -> None:
    current = {"I001": 0}
    files = [
        {
            "code": "F841",
            "filename": "plugins/demo.py",
            "location": {"row": 4, "column": 2},
        }
    ]

    problems = compare(current, {"I001": 1}, [], files)

    assert problems == ["plugins/demo.py:4:2 F841"]


def test_new_error_code_is_an_increase() -> None:
    assert compare({"E902": 1}, {"I001": 5}, []) == ["E902: 0 → 1"]
