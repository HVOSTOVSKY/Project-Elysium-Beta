"""Verify an independent core installation."""
import os
import subprocess
import sys
from types import SimpleNamespace as Obj

from ely.core.personal import owner_scopes


def test_remote_admin_is_not_owner():
    entry = Obj(instance=Obj(tg=Obj(admin_chats=[42])))
    app = Obj(registry=Obj(plugins={'telegram': entry}))
    assert owner_scopes(app) == {'default', 'web:local'}


def test_fresh_profile(tmp_path):
    home = tmp_path / 'Тест 日本語'
    home.mkdir()
    old = home / '.elysium'
    old.mkdir()
    (old / 'ely.toml').write_text('invalid [')
    code = """
from ely.app import App
from pathlib import Path
app = App()
try:
    assert app.cfg.paths.home != Path.home() / '.elysium'
    assert app.cfg.paths.scratch.is_relative_to(app.cfg.paths.home)
    assert app.cfg.paths.db.is_file()
    assert not app.registry.plugins
    assert not app.store.facts()
finally:
    app.close()
"""
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home))
    for key in list(env):
        if key.startswith(('ELY_', 'XDG_')) or key in ('LOCALAPPDATA','APPDATA','PYTHONPATH'):
            del env[key]
    subprocess.run([sys.executable, '-B', '-c', code], env=env, cwd='src', check=True)
    assert list(old.iterdir()) == [old / 'ely.toml']


def test_last_tool_check_can_cancel():
    from ely.kernel import Event
    event = Event("tool.executing", {"tool": "write_file"})
    event.cancel("Previous action has an unknown result")
    assert event.cancelled and event.reason
