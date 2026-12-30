"""Check both server launch forms with a deliberately conflicting parent library."""
import json
import logging
import os
import sys
import time
import venv
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from modules.studio.comfyui.plugin import ComfyPlugin

EXE = "Scripts/python.exe" if os.name == "nt" else "bin/python"


def service(root, **options):
    cfg = SimpleNamespace(paths=SimpleNamespace(home=root.parent),
                          comfyui=dict(options, workdir=str(root), start_timeout_sec=4))
    plugin = object.__new__(ComfyPlugin)
    plugin.setup(SimpleNamespace(cfg=cfg, log=logging.getLogger("test")))
    plugin._probe = lambda: "refused"
    return plugin


@pytest.mark.parametrize("case", ["argv", "legacy", "absolute"])
def test_server_loads_its_own_packages(tmp_path, monkeypatch, case):
    if case == "legacy" and os.name != "posix":
        pytest.skip("legacy shell command parsing is POSIX only")
    root = tmp_path / "Мастерская 東京"
    env = root / ("venv" if case == "argv" else ".venv")
    venv.EnvBuilder(with_pip=False, symlinks=os.name == "posix").create(env)
    packages = next(env.glob("lib/python*/site-packages")) if os.name != "nt" else env / "Lib/site-packages"
    (packages / "marker_origin.py").write_text("source='server'")
    parent = tmp_path / "parent"
    parent.mkdir()
    (parent / "marker_origin.py").write_text("source='launcher'")
    monkeypatch.setenv("PYTHONPATH", str(parent))
    monkeypatch.setenv("VIRTUAL_ENV", str(parent))
    monkeypatch.setenv("PATH", str(parent) + os.pathsep + os.environ.get("PATH", ""))
    marker = root / "ready"
    script = root / "main.py"
    script.write_text("""
import json, marker_origin, os, shutil, sys, time
from pathlib import Path
out = dict(prefix=sys.prefix, active=os.getenv("VIRTUAL_ENV"), module=marker_origin.source,
           nested=shutil.which("python"), path=os.getenv("PYTHONPATH"), args=sys.argv[1:])
Path("result").write_text(json.dumps(out))
Path("result").replace("ready")
time.sleep(30)
""")
    if case == "legacy":
        opts = {"command": "exec ./.venv/bin/python -u main.py --cpu"}
    elif case == "absolute" or os.name == "nt":
        opts = {"argv": [str(env / EXE), "-B", str(script), "--cpu"]}
    else:
        opts = {"argv": ["venv/bin/python", "main.py", "--cpu"]}
    plugin = service(root, **opts)
    before = dict(os.environ)

    def alive():
        for _ in range(150):
            if marker.is_file():
                return True
            if plugin.proc.poll() is not None:
                break
            time.sleep(.02)
        return False

    plugin.alive = alive
    try:
        ok, detail = plugin.start_comfy()
        assert ok, detail
        data = json.loads(marker.read_text())
        assert data["module"] == "server"
        assert data["args"] == ["--cpu"]
        assert Path(data["prefix"]) == env
        assert Path(data["nested"]) == env / EXE
        assert data["active"] == str(env) and data["path"] is None
        assert dict(os.environ) == before
    finally:
        plugin._stop_child()


@pytest.mark.parametrize("case", ["system", "foreign", "wrapper", "custom", "no-config", "shell"])
def test_custom_launch_keeps_the_environment(tmp_path, monkeypatch, case):
    root = tmp_path / "server"
    env = (tmp_path if case == "foreign" else root) / "venv"
    (env / EXE).parent.mkdir(parents=True)
    root.mkdir(exist_ok=True)
    (root / "main.py").touch()
    if case != "no-config":
        (env / "pyvenv.cfg").touch()
    args = [str(env / EXE), "main.py"]
    if case == "system":
        args[0] = sys.executable
    if case == "wrapper":
        args.insert(0, "launcher")
    if case == "custom":
        args[1] = "other.py"
    opts = {"command": "source venv/activate && python main.py"} if case == "shell" else {"argv": args}
    plugin = service(root, **opts)
    monkeypatch.setenv("PYTHONPATH", "custom")
    proc = Mock()
    proc.return_value.poll.return_value = None
    monkeypatch.setattr("subprocess.Popen", proc)
    plugin.alive = lambda: True
    assert plugin._launch_child()[0]
    assert proc.call_args.kwargs["env"] == {**os.environ, "PYTHONUNBUFFERED": "1"}
