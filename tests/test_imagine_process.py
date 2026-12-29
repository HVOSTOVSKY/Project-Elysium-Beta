"""Exercise the packaged Imagine worker in a separate interpreter."""

import hashlib
import importlib
import sys
import venv
from pathlib import Path

from ely.install import install
from tools.package_modules import package


def test_separate_interpreter_loads_installed_engine(tmp_path, monkeypatch):
    archive = package("imagegen", tmp_path)
    home = tmp_path / "profile"
    install(archive, hashlib.sha256(archive.read_bytes()).hexdigest(), home)
    for key in list(sys.modules):
        if key == "imagegen" or key.startswith("imagegen."):
            monkeypatch.delitem(sys.modules, key)
    monkeypatch.syspath_prepend(str(home / "plugins"))
    monkeypatch.setenv("PYTHONNOUSERSITE", "1")
    try:
        worker = importlib.import_module("imagegen.worker")
        engine = importlib.import_module("imagegen.engine")
    finally:
        for key in list(sys.modules):
            if key == "imagegen" or key.startswith("imagegen."):
                sys.modules.pop(key)
    assert home in Path(worker.__file__).parents
    comfy = tmp_path / "comfy"
    venv.EnvBuilder(with_pip=False).create(comfy / "venv")
    request = engine.Request(
        prompt="hills", model_path=str(tmp_path / "absent.safetensors")
    )
    result = worker.run_worker(
        request, str(comfy), str(tmp_path), str(tmp_path / "out"), str(home)
    )
    assert not result["ok"]
    assert "нет на диске" in result["reason"], result
