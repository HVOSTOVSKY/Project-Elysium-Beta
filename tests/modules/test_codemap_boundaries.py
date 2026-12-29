"""A profile inside a larger checkout grants access only to the selected directories."""

import logging
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from ely.core.source_version import worktree_roots
from modules.development.codemap import projects
from modules.development.codemap.plugin import CodeMapPlugin


def git(root, *args):
    subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", *args],
        cwd=root,
        check=True,
        capture_output=True,
    )


@pytest.mark.skipif(not shutil.which("git"), reason="requires a Git worktree")
def test_linked_worktrees_require_selecting_the_checkout_root(tmp_path):
    repo = tmp_path / "Project A"
    repo.mkdir()
    git(repo, "init")
    git(repo, "commit", "--allow-empty", "-m", "fixture")
    other = tmp_path / "Project B"
    git(repo, "worktree", "add", "-b", "test-second", str(other))
    sub = repo / "workspace"
    sub.mkdir()
    assert worktree_roots([sub]) == [sub.resolve()]
    assert set(worktree_roots([repo])) == {repo.resolve(), other.resolve()}
    assert set(worktree_roots([other])) == {repo.resolve(), other.resolve()}


def test_codemap_skips_hidden_trees_and_handles_a_vanishing_file(tmp_path, monkeypatch):
    visible = tmp_path / "ship.py"
    visible.write_text("def first(): pass")
    gone = tmp_path / "gone.py"
    gone.write_text("def obsolete(): pass")
    for name in (".work", "dist", "__pycache__", "node_modules", "target"):
        directory = tmp_path / name
        directory.mkdir()
        (directory / "hidden.py").write_text("def skip_me(): pass")
    scan, stat = os.scandir, Path.stat
    visited = set()

    def trace(directory):
        if not isinstance(directory, int):
            visited.add(Path(directory))
        return scan(directory)

    def race(path, *args, **kwargs):
        if path == gone:
            path.unlink(missing_ok=True)
        return stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "scandir", trace)
    monkeypatch.setattr(Path, "stat", race)
    plugin = CodeMapPlugin()
    plugin.roots, plugin.cache, plugin.log = [tmp_path], {}, logging.getLogger(__name__)
    data = plugin.build()
    assert list(data[tmp_path.name]["modules"]) == ["ship.py"]
    assert visited == {tmp_path}
    assert plugin.build() is data
    visible.write_text("async def second(): pass")
    assert plugin.build()[tmp_path.name]["modules"]["ship.py"]["functions"] == [
        "second"
    ]
    visible.unlink()
    assert not projects.stamp(tmp_path)


def test_codemap_keeps_selected_directory_without_git(tmp_path, monkeypatch):
    (tmp_path / ".git").mkdir()
    monkeypatch.setenv("PATH", "")
    assert worktree_roots([tmp_path]) == [tmp_path.resolve()]
