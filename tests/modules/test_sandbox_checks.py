"""Project checks must never silently retry outside the sandbox."""
import logging
from types import SimpleNamespace as NS

import pytest

from modules.development.sandbox import jail
from plugins.verify.plugin import VerifyPlugin


@pytest.mark.parametrize("available", [False, True])
def test_no_host_fallback(tmp_path, available):
    seen = []
    def refused(*args):
        seen.append(args)
        return None

    plugin = VerifyPlugin.__new__(VerifyPlugin)
    plugin.log = logging.getLogger("tests")
    plugin.timeout = 8.0
    plugins = {"sandbox": NS(instance=NS(jailed_tests=refused))} if available else {}
    plugin.app = NS(registry=NS(plugins=plugins))
    plugin._run = lambda *args, **kwargs: pytest.fail("attempted an unisolated retry")
    ok, reason = plugin._run_tests(["pytest"], tmp_path)
    assert not ok and "песочниц" in reason.lower()
    assert seen == ([(["pytest"], tmp_path, 8.0)] if available else [])


@pytest.mark.parametrize("result", [(True, "checked"), (False, "test failed")])
def test_sandbox_result_is_final(tmp_path, result):
    plugin = VerifyPlugin.__new__(VerifyPlugin)
    entry = NS(instance=NS(jailed_tests=lambda *args: result))
    plugin.app = NS(registry=NS(plugins={"sandbox": entry}))
    assert plugin._run_tests(["pytest"], tmp_path, 3) == result


def test_project_tool_configs_available_from_checkout_and_package(tmp_path):
    args = jail.jail_args(tmp_path)
    for path in ("ruff/ruff.toml", "mypy/config"):
        assert f"{jail.TOOLS_INSIDE}/config/{path}" in args


def test_linked_linter_uses_its_own_read_only_mount(tmp_path, monkeypatch):
    base = tmp_path / "user"
    (base / "bin").mkdir(parents=True)
    executable = tmp_path / "tools" / "ruff"
    executable.parent.mkdir()
    executable.touch(mode=0o755)
    link = base / "bin" / "ruff"
    try:
        link.symlink_to(executable)
    except OSError:
        pytest.skip("links unavailable")
    monkeypatch.setattr(jail.site, "getuserbase", lambda: str(base))
    monkeypatch.setattr(jail.shutil, "which", lambda cmd: str(link))
    binds, path, _ = jail._user_tools()
    dest = f"{jail.TOOLS_INSIDE}/lint/ruff"
    assert dest in binds
    index = binds.index(dest)
    assert binds[index-2:index] == ["--ro-bind", str(executable)]
    assert path.startswith(f"{jail.TOOLS_INSIDE}/lint:")
