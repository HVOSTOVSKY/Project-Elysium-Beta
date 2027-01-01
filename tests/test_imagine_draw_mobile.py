"""Exercise the real Mini App drawing code with a deterministic mobile clock."""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    "case", ["controls", "job", "image", "newer", "denied", "storage", "draw", "edit", "sizes"]
)
def test_draw_recovery(case):
    if not shutil.which("node"):
        pytest.skip("requires node")
    script = ROOT / "modules/communications/miniapp/static/imagine.js"
    if not script.is_file():
        script = ROOT / "plugins/miniapp/static/imagine.js"
    test = Path(__file__).with_suffix(".cjs")
    result = subprocess.run(
        ["node", str(test), str(script), case],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
