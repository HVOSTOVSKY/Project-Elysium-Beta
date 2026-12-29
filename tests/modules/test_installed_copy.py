"""Protect edits and progress when changing profiles or assignments."""
from types import SimpleNamespace

import pytest

from modules.agent.goals.plugin import GoalsPlugin, REMIND_EVERY, STUCK_AFTER
from modules.development.fs.plugin import warn_if_installed


@pytest.mark.parametrize(("deployed", "original"), [
    ("app/plugins/fs/plugin.py", "plugins/fs/plugin.py"),
    ("lib/ely/cli.py", "src/ely/cli.py"),
    ("plugins/fs/plugin.py", "modules/development/fs/plugin.py"),
])
def test_profile_changes_and_source_hint(tmp_path, monkeypatch, deployed, original):
    monkeypatch.chdir(tmp_path)
    profile = tmp_path / "profile"
    source = profile / "workspace"
    upstream = source / original
    upstream.parent.mkdir(parents=True)
    upstream.touch()
    for marker in ("install.sh", "pyproject.toml"):
        (source / marker).touch()
    path = profile / deployed
    path.parent.mkdir(parents=True)
    (path.parent / "plugin.toml").touch()
    monkeypatch.setenv("ELY_HOME", str(profile))
    warning = warn_if_installed(path)
    assert "install.sh" in warning and str(upstream) in warning
    assert not warn_if_installed(upstream)
    assert not warn_if_installed(profile / "app-data" / "note")
    monkeypatch.setenv("ELY_HOME", str(tmp_path / "other"))
    assert not warn_if_installed(path)


def test_new_file_does_not_invent_source_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for marker in ("install.sh", "pyproject.toml"):
        (tmp_path / marker).touch()
    monkeypatch.setenv("ELY_HOME", str(tmp_path / "profile"))
    warning = warn_if_installed(tmp_path / "profile" / "app/plugins/new.py")
    assert warning and str(tmp_path / "plugins/new.py") not in warning


def test_stall_and_progress_belong_to_the_current_goal():
    agent = GoalsPlugin.__new__(GoalsPlugin)
    agent._since_reminder = agent._stuck = 0
    agent._last_done = -1
    goal = dict(id=1, title="intro", spent_steps=3, budget_steps=11)
    agent._active = lambda *args: goal
    agent._steps = lambda gid: [dict(text="write", status="todo")]
    agent._divergence = agent._quality_missing = lambda g: ""

    def tick(count):
        for _ in range(count):
            data = {"result": "ok"}
            agent.remind_inside_turn(SimpleNamespace(data=data, get=data.get))
        return data["result"]

    first = tick(REMIND_EVERY)
    assert "write" in first and "8 steps left" in first
    stuck = tick(REMIND_EVERY * STUCK_AFTER)
    assert "no progress" in stuck and "goal_finish" in stuck
    goal["id"] = 2
    assert tick(REMIND_EVERY) == first.replace("#1", "#2")
    assert "ask the user" in stuck.lower()
