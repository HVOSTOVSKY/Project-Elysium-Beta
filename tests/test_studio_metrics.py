"""Check sound, image and model measurements against known inputs."""

import importlib
import math
import struct
import sys
import wave

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("PIL")

from tools import ablate_metrics, sound_ref


def _wav(path, samples):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(48000)
        w.writeframes(np.asarray(samples, dtype="<i2").tobytes())


def test_one_exact_window_has_spectrum_and_silence_is_not_a_reference(tmp_path, capsys):
    quiet = tmp_path / "тишина.wav"
    _wav(quiet, np.zeros(8192))
    assert sound_ref.profile(str(quiet)) is None
    with pytest.raises(ValueError):
        sound_ref.compare(tmp_path, [])
    tone = tmp_path / "тон.wav"
    _wav(tone, 16000 * np.sin(2 * np.pi * 10 * np.arange(4096) / 4096))
    measured = sound_ref.profile(tone)
    assert measured and all(math.isfinite(v) for v in measured.values())
    assert measured["f0"] == pytest.approx(48000 * 10 / 4096)
    assert measured["пик-ф"] == pytest.approx(3.01, abs=0.02)
    sound_ref.compare(tmp_path, [tone])
    assert "тон.wav\t0.0" in capsys.readouterr().out


@pytest.mark.parametrize(
    "metric", [ablate_metrics.gradient, ablate_metrics.laplacian_var]
)
def test_image_metrics_require_a_neighborhood(metric):
    with pytest.raises(ValueError):
        metric(np.zeros((1, 1)))
    assert metric(np.ones((16, 16))) == 0
    pattern = np.indices((16, 16)).sum(axis=0) % 2
    assert metric(pattern) > 0


def test_gguf_metadata_import_has_no_side_effects_and_checks_lengths(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(sys, "argv", ["tool", "--unrelated-flag"])
    info = importlib.import_module("tools.gguf_info")
    path = tmp_path / "sample.gguf"
    header = struct.pack("<4sIQQ", b"GGUF", 3, 0, 1)
    key = b"general.name"
    prefix = header + struct.pack("<Q", len(key)) + key + struct.pack("<I", 8)
    path.write_bytes(prefix + struct.pack("<Q", 2) + b"ok")
    assert info.inspect(path)["general.name"] == "ok"
    for raw in (
        prefix + struct.pack("<Q", 10) + b"X",
        prefix + struct.pack("<Q", 2**63),
        header[:10],
    ):
        path.write_bytes(raw)
        with pytest.raises(ValueError):
            info.inspect(path)


def test_gguf_array_preview_keeps_next_field_aligned(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["tool"])
    info = importlib.import_module("tools.gguf_info")
    path = tmp_path / "array.gguf"
    data = struct.pack("<4sIQQ", b"GGUF", 3, 0, 2)
    key = b"general.expert"
    data += (
        struct.pack("<Q", len(key)) + key + struct.pack("<IIQ8I", 9, 4, 8, *range(8))
    )
    key = b"test.block_count"
    data += struct.pack("<Q", len(key)) + key + struct.pack("<II", 4, 31)
    path.write_bytes(data)
    assert info.inspect(path)["test.block_count"] == 31


def test_multichannel_wav_keeps_the_front_pair(tmp_path):
    path = tmp_path / "surround.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(4)
        w.setsampwidth(2)
        w.setframerate(48000)
        w.writeframes(struct.pack("<hhhh", -1024, 2048, 4000, 5000))
    sr, left, right = sound_ref.read(path)
    assert sr == 48000 and left[0] == -1 / 32 and right[0] == 1 / 16


def test_model_report_keeps_local_uri_and_escapes_labels(tmp_path):
    from tools.compare_models import report

    image = tmp_path / "тест's #3.png"
    page = report(
        [{"модель": "A&B", "задача": "<тест>", "путь": str(image), "секунды": 1.2}],
        tmp_path / "report.html",
    ).read_text()
    assert f"src='{image.as_uri()}'" in page
    assert "alt='A&amp;B — &lt;тест&gt;'" in page


def test_single_model_root_matches_the_agent(tmp_path, monkeypatch):
    from modules.studio.imagegen.plugin import ImagegenPlugin
    from tools import ablate

    monkeypatch.setattr(ablate, "CONFIG_HOME", tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    section = {"roots": "~/models", "comfy_root": "~/comfy"}
    (tmp_path / "ely.toml").write_text(
        '[imagegen]\nroots="~/models"\ncomfy_root="~/comfy"\n'
    )
    plugin = object.__new__(ImagegenPlugin)
    monkeypatch.setattr(plugin, "_section", lambda: section)
    assert ablate.config() == (str(tmp_path / "comfy"), str(tmp_path / "models"))
    assert ablate.config() == (plugin.comfy_root(), plugin._roots()[0])
    section["roots"] = ["", "a", "b"]
    assert plugin._roots() == ["a", "b"]


def test_imagine_reuses_configured_comfy_workdir(tmp_path, monkeypatch):
    import os
    from types import SimpleNamespace

    from modules.studio.imagegen.plugin import ImagegenPlugin
    from modules.studio.imagegen.worker import venv_python
    from tools import ablate

    monkeypatch.setattr(ablate, "CONFIG_HOME", tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("ELY_HOME", str(tmp_path / "profile"))
    base = tmp_path / "Existing Comfy"
    python = base / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    python.parent.mkdir(parents=True)
    python.touch()
    python.chmod(0o755)
    (tmp_path / "ely.toml").write_text(
        '[comfyui]\nworkdir="~/Existing Comfy"\n[imagegen]\nroots=["~/data/models"]\n'
    )
    cfg = SimpleNamespace(imagegen={"roots": ["~/data/models"]},
                          comfyui={"workdir": "~/Existing Comfy"})
    plugin = object.__new__(ImagegenPlugin)
    plugin.ctx = SimpleNamespace(cfg=cfg)
    assert plugin.comfy_root() == str(base)
    assert venv_python(plugin.comfy_root()) == str(python)
    assert ablate.config() == (str(base), str(tmp_path / "data/models"))
    cfg.imagegen["comfy_root"] = "~/explicit"
    assert plugin.comfy_root() == str(tmp_path / "explicit")
    cfg.imagegen["comfy_root"] = " "
    cfg.comfyui = {}
    assert plugin.comfy_root() == str(tmp_path / "profile/engines/ComfyUI")


@pytest.mark.parametrize("locale", ["ru", "en", "ja", "zh"])
def test_missing_comfy_is_detected_before_lending_vram(tmp_path, monkeypatch, locale):
    from types import SimpleNamespace

    from modules.studio.imagegen.engine import Request
    from modules.studio.imagegen.plugin import ImagegenPlugin

    missing = tmp_path / "unmounted"
    plugin = object.__new__(ImagegenPlugin)
    plugin.registry = SimpleNamespace(entries=[SimpleNamespace(gaps=[])])
    plugin.ctx = SimpleNamespace(cfg=SimpleNamespace(locale=locale, comfyui={"workdir": str(missing)}))
    plugin.dir = tmp_path / "imagegen"
    engine = plugin._engine()
    assert engine.locale == locale
    monkeypatch.setattr(engine, "parts_for", lambda *_: ({"whole": True}, ""))
    ready, message = plugin.health()
    assert not ready and str(missing) in message
    verdict = engine.check(Request(prompt="hills", model_path=str(tmp_path / "test")))
    assert not verdict and verdict.reason == message
    assert "[comfyui]" in message and "[imagegen]" in message
    missing.mkdir()
    assert not plugin.health()[0]
    (missing / "main.py").touch()
    (missing / "venv").mkdir()
    assert not plugin.health()[0]
    import venv
    venv.EnvBuilder(with_pip=False).create(missing / "venv")
    assert plugin.health()[0]


def test_worker_inside_comfy_environment_is_ready(tmp_path, monkeypatch):
    import os

    from modules.studio.imagegen import worker

    (tmp_path / "main.py").touch()
    exe = tmp_path / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    exe.parent.mkdir(parents=True)
    exe.touch(mode=0o755)
    monkeypatch.setattr(sys, "executable", str(exe))
    assert worker.runtime_problem(str(tmp_path), "ru") == ""
