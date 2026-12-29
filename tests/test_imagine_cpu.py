"""Check the device boundary between the launcher, Imagine and its child."""

import logging
import os
import sys
from types import SimpleNamespace

import pytest

from modules.studio.imagegen import worker
from modules.studio.imagegen.engine import Request
from modules.studio.imagegen.plugin import ImagegenPlugin


def configure(root, **launch):
    studio = ImagegenPlugin()
    cfg = SimpleNamespace(imagegen={"comfy_root": str(root)}, comfyui=launch)
    studio.ctx = SimpleNamespace(cfg=cfg)
    studio.dir = root
    studio.log = logging.getLogger("imagine-test")
    studio.app = SimpleNamespace(registry=SimpleNamespace(services={"models": object()}))
    return studio


@pytest.mark.parametrize("launch, cpu", [
    ({}, False),
    ({"argv": ["python", "main.py", "--cpu"]}, True),
    ({"argv": ["python", "-u", "./main.py", "--cpu", "--port", "8188"]}, True),
    ({"argv": ["python", "main.py", "--cpu-vae"]}, False),
    ({"argv": ["python", "main.py", "--output-directory", "cache/--cpu"]}, False),
    ({"argv": ["python", "main.py", "--", "--cpu"]}, False),
    ({"argv": ["python", "main.py", "--cpu", None]}, False),
    ({"argv": ["python", "main.py"], "command": "python main.py --cpu"}, False),
    ({"command": "python main.py --cpu && exit"}, False),
    ({"command": "python main.py # --cpu"}, False),
    ({"command": "python main.py '--cpu"}, False),
    ({"command": "sh -c 'python main.py --cpu'"}, False),
])
def test_only_explicit_cpu_skips_the_render_loan(tmp_path, launch, cpu):
    studio = configure(tmp_path, **launch)
    service = studio.app.registry.services["models"]
    assert studio._models_service() is (None if cpu else service)


def test_device_belongs_to_the_selected_installation(tmp_path):
    root = tmp_path / "Studio A"
    other = tmp_path / "Studio B"
    studio = configure(root, workdir=str(other), argv=["python", "main.py", "--cpu"])
    assert studio._models_service() is not None
    studio.ctx.cfg.comfyui = {"argv": ["python", str(other / "main.py"), "--cpu"]}
    assert studio._models_service() is not None
    studio.ctx.cfg.comfyui = {"argv": ["python", str(root / "main.py"), "--cpu"]}
    assert studio._models_service() is None
    assert studio._models_service(training=True) is studio.app.registry.services["models"]


@pytest.mark.skipif(os.name != "posix", reason="POSIX launch syntax")
def test_simple_legacy_command_is_inspected_without_execution(tmp_path):
    script = tmp_path / "never run"
    script.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    studio = configure(tmp_path, command=f'exec "{script}" -u "main.py" --cpu')
    assert studio._models_service() is None


@pytest.mark.parametrize("cpu", [True, False])
def test_device_is_set_before_the_child_imports_the_engine(tmp_path, monkeypatch, cpu):
    (tmp_path / "comfy").mkdir()
    (tmp_path / "comfy/__init__.py").touch()
    (tmp_path / "comfy/cli_args.py").write_text(
        "from types import SimpleNamespace\nargs = SimpleNamespace(cpu=False)\n", encoding="utf-8")
    (tmp_path / "engine.py").write_text("""
import os, pathlib, sys
from types import SimpleNamespace as Request
from comfy.cli_args import args
cpu = args.cpu
class Engine:
    def __init__(self, **kw):
        assert not kw['dynamic_vram']
        assert os.environ['CUDA_VISIBLE_DEVICES'] == ('' if cpu else '5')
    def generate(self, request):
        assert 'never-forward' not in pathlib.Path(sys.argv[1]).read_text(encoding='utf-8')
        raise RuntimeError('probe cpu=' + str(cpu))
""", encoding="utf-8")
    monkeypatch.setattr(worker, "__file__", str(tmp_path / "worker.py"))
    monkeypatch.setattr(worker, "venv_python", lambda _: sys.executable)
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "5")
    probes = []
    monkeypatch.setattr(worker, "wants_dynamic_vram", lambda name: probes.append(name))
    flag = "--cpu" if cpu else "--cpu-vae"
    studio = configure(tmp_path, argv=["python", "main.py", flag, "--output-directory", "never-forward"])
    answer = studio._run_worker(Request("sky", model_path="sky.sft"), studio._engine())
    assert answer["reason"] == f"RuntimeError: probe cpu={cpu}", answer
    assert os.environ["CUDA_VISIBLE_DEVICES"] == "5"
    assert probes == ([] if cpu else ["sky.sft"])


@pytest.mark.parametrize("training", [False, True])
def test_comic_batch_restores_only_a_borrowed_model(tmp_path, monkeypatch, training):
    from modules.studio.imagegen.comics import batch
    from modules.studio.imagegen.comics import training as trainer

    studio = configure(tmp_path, argv=["python", "main.py", "--cpu"])
    events = []
    studio.app.registry.services["models"] = SimpleNamespace(
        current="chat", release_vram=lambda: events.append("release"),
        model_start=lambda name: events.append(name))
    monkeypatch.setattr(studio, "_runtime_problem", lambda: "")
    monkeypatch.setattr(batch.creative, "submit", lambda key, kind, scope, run, cancel: run())
    monkeypatch.setattr(batch, "draw_frame", lambda *a: ("frame.png", ""))
    monkeypatch.setattr(trainer, "train", lambda *a: ("adapter.sft", ""))
    original = batch.VramLoan.__exit__

    def finish(loan, *exc):
        events.append(bool(next(iter(studio._jobs.values()))["text"]))
        return original(loan, *exc)

    monkeypatch.setattr(batch.VramLoan, "__exit__", finish)
    action = "comic_train" if training else "comic_batch"
    result = batch.submit(studio, {"action": action, "frames": [{"prompt": "blue sky"}]})
    job = studio._jobs[result["job"]]
    assert job["paths"] == (["adapter.sft"] if training else ["frame.png"]), job
    assert events == (["release", True, "chat"] if training else [False])
