"""Saving a plan must not overwrite adjacent work or confuse failed telemetry with zero."""
import sys
from types import SimpleNamespace as NS

import pytest

from modules.agent.goals.plugin import GoalsPlugin
from modules.studio.imagegen.budget import vram_free


@pytest.mark.parametrize("available,free,expected", [
    (True, 0, 0.0),
    (True, 2**31, 2.0),
    (False, None, -1.0),
])
def test_cuda_availability(monkeypatch, available, free, expected):
    cuda = NS(is_available=lambda: available, mem_get_info=lambda: (free, 2**32))
    monkeypatch.setitem(sys.modules, "torch", NS(cuda=cuda))
    assert vram_free() == expected


def test_plan_does_not_replace_other_work(tmp_path):
    plugin = GoalsPlugin.__new__(GoalsPlugin)
    plugin.ctx = NS(cfg=NS(locale="en"))
    dest = tmp_path / "plan.md"
    other = dest.with_suffix(".tmp")
    other.write_text("draft", encoding="utf-8")
    row = dict(title="Try", budget_steps=4, status="active", done_when="reviewed",
               spent_steps=1, work_quality="{}", note="", plan_path=str(dest))
    plugin.store = NS(db=NS(execute=lambda *_: NS(fetchone=lambda: row)))
    plugin._steps = lambda _: [dict(status="todo", note="", text="check", n=1)]
    plugin._write_plan(1)
    assert "goal_step_done(n)" in dest.read_text(encoding="utf-8")
    assert other.read_text(encoding="utf-8") == "draft"
    assert set(tmp_path.iterdir()) == {dest, other}
