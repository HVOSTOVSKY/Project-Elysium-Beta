"""Keep the presentation examples in sync with their local sources."""

import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "bundled_skills/presentation-design"


def test_generated_examples_match_sources(tmp_path):
    lib = shutil.copytree(ROOT / "lib", tmp_path / "lib")
    examples = ["components", "charts", "effects", "svg-effects", "styles"]
    for name in examples:
        (lib / f"{name}.html").unlink()
    subprocess.run(
        [sys.executable, "-I", "-B", str(lib / "_src/_build.py")],
        cwd=tmp_path,
        check=True,
        timeout=20,
    )
    for name in examples:
        filename = f"{name}.html"
        assert (lib / filename).read_text(encoding="utf8") == (
            ROOT / "lib" / filename
        ).read_text(encoding="utf8"), filename


def test_example_notes_and_external_resources():
    comments = re.compile(r"<!--.*?-->|/\*.*?\*/|(?<!\S)//[^\n]*", re.S)
    external = re.compile(
        r"""<(?:link|script|img|iframe)\b[^>]*\b(?:href|src)\s*=\s*['"](?:https?:)?//""",
        re.I,
    )
    failures = []
    files = sorted(ROOT.rglob("*.html"))
    assert len(list((ROOT / "templates").glob("*.html"))) >= 31
    for file in files:
        body = file.read_text(encoding="utf8")
        if any(re.search("[А-Яа-яЁё]", note) for note in comments.findall(body)):
            failures.append(f"{file.name} comments")
        if external.search(comments.sub("", body)):
            failures.append(f"{file.name} external resource")
    assert not failures, failures[:10]


def test_checker_rejects_empty_invocation(tmp_path):
    import pytest

    node = shutil.which("node")
    if not node:
        pytest.skip("Requires Node")
    result = subprocess.run(
        [node, str(ROOT / "lib/_src/qa.mjs")],
        env={"CHROME": str(tmp_path / "absent"), "TMPDIR": str(tmp_path / "missing")},
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 2
    assert "Usage:" in result.stderr
    assert "ENOENT" not in result.stderr
