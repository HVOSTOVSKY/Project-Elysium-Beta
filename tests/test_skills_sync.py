"""Check public delivery, repeat sync, tool hints and manifest compatibility."""

import tomllib
from pathlib import Path

import pytest

from modules.agent.skills.library import sync_bundled
from modules.agent.skills.plugin import SkillsPlugin
from modules.agent.skills.suggest import format_tool_hint, tool_skill_candidates


def test_sync_bundled(tmp_path):
    source, dest = tmp_path / "поставка", tmp_path / "библиотека"
    with pytest.raises(FileNotFoundError):
        sync_bundled(source, dest)
    for name in ("alpha", "beta"):
        (source / name).mkdir(parents=True)
        (source / name / "SKILL.md").write_text(f"# {name}")
    (source / "empty").mkdir()
    (source / "alpha" / "__pycache__").mkdir()
    (source / "alpha" / "__pycache__" / "x.pyc").write_text("unused")
    (source / "alpha" / "old.bak.md").write_text("unused")
    assert sync_bundled(source, dest) == 2
    assert sorted(
        str(f.relative_to(dest / "core"))
        for f in (dest / "core").rglob("*")
        if f.is_file()
    ) == ["alpha/SKILL.md", "beta/SKILL.md"]
    personal = dest / "core" / "personal" / "SKILL.md"
    personal.parent.mkdir()
    personal.write_text("Keep this")
    (source / "alpha" / "SKILL.md").write_text("Revised")
    for _ in range(2):
        assert sync_bundled(source, dest) == 2
        assert (dest / "core" / "alpha" / "SKILL.md").read_text() == "Revised"
        assert [f.read_text() for f in (dest / ".history" / "alpha").glob("*.md")] == [
            "# alpha"
        ]
        assert personal.read_text() == "Keep this"


@pytest.mark.parametrize(
    "tool,path,want",
    [
        ("write_file", "web/index.html", "web-frontend"),
        ("write_file", "panel/theme.css", "web-frontend"),
        ("write_file", "tests/test_demo.py", "testing"),
        ("patch", "plugins/example.py", "python-craft"),
        ("git_commit", "", "code-review"),
        ("read_file", "sample.py", ""),
        ("write_file", "", ""),
        ("skill_load", "", ""),
    ],
)
def test_tool_hint(tool, path, want):
    pairs = tool_skill_candidates(tool, {"path": path} if path else {})
    assert [name for name, _ in pairs] == ([want] if want else [])
    if want:
        assert f'skill_load("{want}")' in format_tool_hint(pairs)
    else:
        assert format_tool_hint(pairs) == ""
    both = format_tool_hint([("code-review", ""), ("python-craft", "")])
    assert "code-review" in both and "python-craft" in both


def test_manifest_version_match():
    root = Path(__file__).resolve().parents[1] / "modules/agent/skills"
    with (root / "plugin.toml").open("rb") as f:
        assert tomllib.load(f)["version"] == SkillsPlugin.manifest.version
