"""Project tools must follow the selected configuration, even if another home exists."""

import logging
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from ely.kernel.config import Config
from modules.agent.abilities.plugin import AbilitiesPlugin
from modules.agent.goals.project_quality import ProjectQualityMixin
from modules.agent.pulse.plugin import PulsePlugin
from modules.communications.local_web.workshop import WorkshopMixin
from modules.development.codemap.plugin import CodeMapPlugin
from modules.development.selfdev.plugin import SelfDevPlugin
from modules.diagnostics.watchdog.plugin import WatchdogPlugin


@pytest.fixture(params=["workspace", "Код 事業"])
def profile(tmp_path, monkeypatch, request):
    wrong = tmp_path / "other" / "workspace"
    wrong.mkdir(parents=True)
    (wrong / "wrong.py").touch()
    monkeypatch.setenv("ELY_HOME", str(wrong.parent))
    config = tmp_path / "selected.toml"
    workdir = request.param
    raw = '[paths]\nhome = "Дом 東京"\n'
    if workdir != "workspace":
        raw += f'workdir = "{workdir}"\n'
    config.write_text(raw, encoding="utf-8")
    cfg = Config.load(config)
    home = (tmp_path / "Дом 東京").resolve()
    target = home / workdir
    assert cfg.paths.home == home and cfg.paths.workdir == target
    target.mkdir(exist_ok=True)
    (target / "right.py").touch()
    (home / "sandbox").mkdir(exist_ok=True)
    if workdir != "workspace":
        (home / "workspace").mkdir(exist_ok=True)
    return NS(cfg=cfg, home=home, log=logging.getLogger(__name__)), target, wrong.resolve()


def clients(ctx):
    web = WorkshopMixin()
    web.ctx = ctx
    goals = ProjectQualityMixin()
    goals.ctx = ctx
    goals.app = NS(registry=NS(plugins={"local_web": NS(instance=web)}))
    return web, goals


def test_ide_and_goals_share_project_boundaries(profile, tmp_path):
    ctx, target, wrong = profile
    extra = tmp_path.resolve() / "extra"
    extra.mkdir()
    ctx.cfg.local_web = {"ide_roots": [str(extra)]}
    web, goals = clients(ctx)
    expected = {ctx.home / "sandbox", target, extra}
    assert set(web.ide_roots()) == set(goals._project_roots()) == expected
    assert web._inside(str(target / "right.py")) == target / "right.py"
    with pytest.raises(ValueError):
        web._inside(str(wrong / "wrong.py"))
    with pytest.raises(ValueError):
        web._inside(str(wrong / "new.py"), must_exist=False)
    goals.app = None
    assert goals._project_roots() == [ctx.home / "sandbox"]


@pytest.mark.parametrize(("plugin", "name", "setting", "attr"), [
    (WatchdogPlugin, "watchdog", "repo", "repo"),
    (PulsePlugin, "pulse", "repos", "repos"),
    (SelfDevPlugin, "selfdev", "repo", "repo"),
    (CodeMapPlugin, "codemap", "projects", "roots"),
    (AbilitiesPlugin, "abilities", "repo", "repo"),
])
@pytest.mark.parametrize("override", [False, True])
def test_one_active_workspace(profile, tmp_path, plugin, name, setting, attr, override):
    ctx, target, wrong = profile
    expected = target
    if override:
        expected = tmp_path.resolve() / "explicit"
        expected.mkdir()
        value = str(expected)
        setattr(ctx.cfg, name, {setting: value if attr == "repo" else [value]})
    obj = plugin()
    obj.setup(ctx)
    value = getattr(obj, attr)
    roots = {value} if isinstance(value, Path) else set(value)
    assert wrong not in roots
    if name == "codemap" and not override:
        assert expected in roots
        if target.name != "workspace":
            assert ctx.home / "workspace" not in roots
    else:
        assert roots == {expected}
