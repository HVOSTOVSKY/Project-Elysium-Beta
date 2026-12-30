"""Recover from a CUDA prompt graph allocation failure without changing the model."""

import logging
import os
from types import SimpleNamespace

import pytest

from ely.core.vram import VramLoan
from ely.kernel.config import ModelCfg, ModelProfile
from plugins.models import plugin

CUDA = b"ggml_backend_cuda_buffer_type_alloc_buffer: cudaMalloc failed: out of memory\n"
GRAPH = b"graph_reserve: failed to allocate compute buffers\n"
PREFILL = b"llama_init_from_model: failed to initialize the context: failed to allocate compute pp buffers\n"
OOM = CUDA + GRAPH + PREFILL + b"srv  server_run_i: exiting due to model loading error\n"
REDUCED = ["--ubatch-size", "128"]


class FakeServer:
    def __init__(self, outcome, pid):
        self.rc = 1 if outcome is not None else None
        self.pid = pid

    def poll(self):
        return self.rc

    def terminate(self):
        self.rc = 0

    def wait(self, timeout):
        return self.rc


@pytest.fixture
def lab(tmp_path, monkeypatch):
    service = plugin.ModelsPlugin()
    weights = tmp_path / "local.gguf"
    weights.touch()
    prof = ModelProfile(gguf=str(weights), alias="Local", ctx=65586, ngl=99)
    cfg = SimpleNamespace(
        paths=SimpleNamespace(home=tmp_path), profiles={"chat": prof},
        model=ModelCfg(base_url="http://127.0.0.1:8711/v1"), router={},
    )
    lab = SimpleNamespace(service=service, prof=prof, outcomes=[], commands=[], events=[],
                          extras=[], checks=[])
    for env in ("LLAMA_ARG_UBATCH", "LLAMA_ARG_BATCH"):
        monkeypatch.delenv(env, raising=False)

    def emit(name, **data):
        if name == "model.command":
            data["cmd"].extend(lab.extras)
        elif name in ("model.up", "model.down"):
            lab.events.append((name, data))
        return SimpleNamespace(cancelled=False)

    def launch(cmd, stdout, **_):
        lab.commands.append(list(cmd))
        assert lab.outcomes, "unplanned process launch"
        output = lab.outcomes.pop(0)
        os.write(stdout.fileno(), output or b"")
        return FakeServer(output, 1000 + len(lab.commands))

    lab.ctx = SimpleNamespace(
        cfg=cfg, log=logging.getLogger("test.models"), bus=SimpleNamespace(emit=emit),
        llm=SimpleNamespace(use_profile=lambda p: None),
    )
    monkeypatch.setattr(plugin.subprocess, "Popen", launch)
    service.alive = lambda: service.proc is not None and service.proc.poll() is None
    service.ready = lambda alias: service.alive() and alias == prof.alias
    service._wait_port_free = lambda port, timeout: lab.checks.append((port, timeout)) is None
    service._wait_vram_free = lambda: True
    service.free_vram_mb = lambda: None
    service.setup(lab.ctx)
    return lab


@pytest.mark.parametrize("extras", [[], ["--cache-ram", "4096"]])
def test_one_smaller_prompt_batch_without_losing_the_launch_plan(lab, extras):
    lab.extras = extras
    lab.outcomes = [OOM, None]
    before = lab.service._command(lab.prof)
    result = lab.service.model_start("chat")
    assert not result.startswith("ОШИБКА")
    assert lab.commands == [before + extras, before + extras + REDUCED]
    assert lab.service._command(lab.prof) == before
    assert lab.checks == [(8711, 60), (8711, 30)]
    assert [name for name, _ in lab.events] == ["model.up"]
    assert lab.events[0][1]["cmd"] == lab.commands[-1]
    assert lab.service.current == "chat" and lab.service.cfg.model.ctx == 65586
    assert not lab.service.starting()


@pytest.mark.parametrize(("args", "env"), [
    (["-ub", "512"], {}),
    (["--ubatch_size", "64"], {}),
    (["--batch_size", "64"], {}),
    (["--ubatch-size=64"], {}),
    (["-ub=128"], {}),
    (["--ubatch-size", "1024"], {}),
    ([], {"LLAMA_ARG_UBATCH": "512"}),
    (["--batch-size", "64"], {}),
    (["-b=128"], {}),
    ([], {"LLAMA_ARG_BATCH": "32"}),
])
def test_no_override_or_ineffective_retry(lab, args, env, monkeypatch):
    lab.prof.extra_args = list(args)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    lab.outcomes = [OOM]
    assert lab.service.model_start("chat").startswith("ОШИБКА")
    assert lab.commands == [lab.service._command(lab.prof)]
    assert lab.events == []


def test_only_successful_plans_are_remembered_during_a_loan(lab):
    lab.outcomes = [OOM, None, None, None]
    cmd = lab.service._command(lab.prof)
    lab.service.model_start("chat")
    with VramLoan(lab.service, required=True, retry_seconds=0):
        assert lab.service.current == ""
    assert lab.commands == [cmd, cmd + REDUCED, cmd + REDUCED]
    assert lab.service.current == "chat"
    lab.service.model_stop()
    lab.service.setup(lab.ctx)
    lab.service.model_start("chat")
    assert lab.commands[-1] == cmd


def test_failed_retry_stays_failed_and_never_persists(lab):
    lab.outcomes = [OOM, OOM, None]
    lab.extras = ["--cache-ram", "1024"]
    assert lab.service.model_start("chat").startswith("ОШИБКА")
    assert len(lab.commands) == 2
    assert lab.events == [] and not lab.service.current
    assert not lab.service.statefile.exists() and not lab.service.pidfile.exists()
    assert not lab.service.model_start("chat").startswith("ОШИБКА")
    assert lab.commands[-1] == lab.commands[0]


@pytest.mark.parametrize("error", [
    CUDA + b"failed to allocate model weights",
    GRAPH + PREFILL,
    b"cudaMalloc failed: out of memory\nfailed to allocate KV cache",
    b"couldn't bind to address",
    b"unknown argument --ubatch-size",
    b"",
])
def test_other_failures_do_not_trigger_a_compute_retry(lab, error):
    lab.service.logfile.write_bytes(OOM)
    lab.outcomes = [error]
    result = lab.service.model_start("chat")
    assert result.startswith("ОШИБКА") and len(lab.commands) == 1
    assert not lab.events


def test_port_must_still_be_free_for_the_retry(lab):
    waits = iter([True, False])
    lab.service._wait_port_free = lambda *a, **kw: next(waits)
    lab.outcomes = [OOM]
    assert "порт 8711 занят" in lab.service.model_start("chat")
    assert len(lab.commands) == 1 and not lab.events


@pytest.mark.parametrize("changed", ["file", "command", "profile", "explicit", "engine"])
def test_remembered_batch_never_follows_a_different_model_or_command(lab, changed):
    from pathlib import Path

    lab.outcomes = [OOM, None, None]
    lab.service.model_start("chat")
    lab.service.model_stop()
    target = "chat"
    if changed == "file":
        Path(lab.prof.gguf).write_bytes(b"new contents at the same location")
    elif changed == "command":
        lab.prof.ctx = 2048
    elif changed == "profile":
        target = "second"
        lab.service.profiles[target] = lab.prof
    elif changed == "explicit":
        lab.prof.extra_args = ["-ub", "256"]
    else:
        lab.extras = ["--cache-ram", "2048"]
    lab.service.model_start(target)
    assert lab.commands[-1] == lab.service._command(lab.prof) + lab.extras


def test_eviction_when_a_previously_good_retry_fails(lab):
    lab.outcomes = [OOM, None, OOM, None]
    cmd = lab.service._command(lab.prof)
    lab.service.model_start("chat")
    lab.service.model_stop()
    assert lab.service.model_start("chat").startswith("ОШИБКА")
    assert lab.service.model_start("chat").startswith("модель")
    assert lab.commands == [cmd, cmd + REDUCED, cmd + REDUCED, cmd]


def test_normal_engine_fallback_still_works(lab):
    lab.extras = ["--not-supported"]
    lab.outcomes = [b"unexpected argument", None]
    cmd = lab.service._command(lab.prof)
    result = lab.service.model_start("chat")
    assert "без добавок" in result
    assert lab.commands == [cmd + lab.extras, cmd]
