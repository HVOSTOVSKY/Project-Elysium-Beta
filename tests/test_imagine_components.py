"""Verify Imagine preflight without importing torch or loading weights."""

import json
import logging
import struct
import venv
from types import SimpleNamespace

import pytest

from ely import hardware
from modules.studio.imagegen import auto, budget, ddrk, edit, moss_control
from modules.studio.imagegen.engine import Engine, Request, clip_type_for
from modules.studio.imagegen.parts import missing_parts
from modules.studio.imagegen.plugin import ImagegenPlugin
from modules.studio.imagegen.registry import Registry, entry_from_raw
from modules.studio.imagegen.shop import ShopMixin


@pytest.mark.parametrize(("base", "wanted"), [
    ("Krea 2 Turbo", "KREA2"),
    ("MOSS Image Distilled", "MOSS_IMAGE"),
    ("Anima Lightning", "ANIMA"),
    ("Qwen Base", "QWEN_IMAGE"),
    ("SDXL 1.0", "STABLE_DIFFUSION"),
])
def test_encoder_for_local_family(base, wanted):
    types = SimpleNamespace(STABLE_DIFFUSION="STABLE_DIFFUSION")
    setattr(types, wanted, wanted)
    assert clip_type_for(base, types) == wanted


def test_missing_typed_encoder_is_not_silent():
    types = SimpleNamespace(STABLE_DIFFUSION=1)
    assert clip_type_for("Anima Turbo", types) == 1
    with pytest.raises(RuntimeError, match="KREA2"):
        clip_type_for("Krea 2 Turbo", types)


def test_local_registry_and_existing_library_agree(tmp_path):
    entry = {"path": "local.sft", "name": "local.sft", "kind": "diffusion_models"}
    model = entry_from_raw(dict(entry, local={"ss_base_model_version": "Krea 2 Turbo"}))
    assert model.base == "Krea 2"
    assert missing_parts("Krea 2 Turbo", {"diffusion"}) == missing_parts(model.base, {"diffusion"})
    path = tmp_path / "library.json"
    data = json.dumps({"entries": [dict(entry, base="Krea 2 Turbo")]})
    path.write_text(data)
    registry = Registry(path)
    assert registry.load() == 1
    assert registry.entries[0].base == model.base
    assert path.read_text() == data


def test_ddrk_receives_the_same_family_as_the_loader():
    request = Request("sky", base="MOSS Image Distilled", sampler_engine="ddrk",
                      steps=25, quality="fast")
    ddrk.configure(request, explicit_steps=0)
    assert request.steps == 10
    assert Request("sky", base="Unknown Turbo").base == "Unknown Turbo"


@pytest.mark.parametrize("header", [b"null", b'["model.diffusion_model.x"]', b"42"])
def test_non_object_header_has_a_diagnostic(tmp_path, header):
    model = tmp_path / "broken.safetensors"
    model.write_bytes(struct.pack("<Q", len(header)) + header)
    parts, reason = Engine("", str(tmp_path)).parts_for(str(model), "Krea 2")
    assert not parts and "broken.safetensors" in reason


@pytest.mark.parametrize("free_mb", [0, 2048, 12288])
def test_selection_and_preflight_observe_same_memory(monkeypatch, free_mb):
    monkeypatch.setattr(hardware, "memory", lambda: (16384, free_mb))
    assert auto.free_ram_gb() == budget.ram_available() == free_mb / 1024
    assert budget.afford_ram(6).ok == (free_mb >= 9 * 1024)


def checkpoint(path, *keys):
    tensor = {"dtype": "F32", "shape": [1]}
    data = {key: dict(tensor, data_offsets=[4 * i, 4 * i + 4]) for i, key in enumerate(keys)}
    raw = json.dumps(data).encode()
    raw += b" " * (-len(raw) % 8)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(struct.pack("<Q", len(raw)) + raw + bytes(4 * len(keys)))
    return path


@pytest.mark.parametrize("available", [True, False])
def test_embedded_text_and_external_vae(tmp_path, monkeypatch, available):
    import sys
    import time
    from unittest.mock import Mock

    path = checkpoint(tmp_path / "local.safetensors", "model.diffusion_model.x", "cond_stage_model.y")
    vae = checkpoint(tmp_path / "vae/qwenimagevae_v10.safetensors", "decoder.z")
    request = Request("sky", base="Krea 2", model_path=str(path))
    engine = Engine("", str(tmp_path))
    parts, reason = engine.parts_for(str(path), request.base)
    assert not reason and parts == {"whole": False, "vae": str(vae)}

    clip = Mock()
    clip.encode_from_tokens_scheduled.return_value = []
    sd = Mock()
    sd.load_checkpoint_guess_config.return_value = (None, clip if available else None, None, None)
    monkeypatch.setattr(engine, "_load_comfy", lambda: (sd, None, Mock(), None))
    monkeypatch.setattr(engine, "apply_loras", lambda m, c, r: (m, c, []))
    monkeypatch.setattr(engine, "_sample", Mock())
    monkeypatch.setattr(engine, "_decode", Mock(return_value="out.png"))
    engine_module = sys.modules[Engine.__module__]
    monkeypatch.setattr(engine_module, "afford_ram", Mock(return_value=budget.Verdict(True)))
    monkeypatch.setattr(engine_module, "free_memory", Mock())
    result = engine_module.Result()
    if available:
        assert engine._split(request, parts, result, time.monotonic()).ok
        assert clip.tokenize.call_count == 2
        sd.load_diffusion_model.assert_called_once_with(str(path))
        sd.VAE.assert_called_once()
    else:
        with pytest.raises(RuntimeError, match="local.safetensors"):
            engine._split(request, parts, result, time.monotonic())
        sd.load_diffusion_model.assert_not_called()
    sd.load_checkpoint_guess_config.assert_called_once_with(
        str(path), output_model=False, output_vae=False, output_clip=True, output_clipvision=False)
    sd.load_clip.assert_not_called()


def test_native_windows_reading_reaches_imagine(monkeypatch):
    def read(address):
        status = address._obj
        status.total = 32 * 1024**3
        status.free = 12 * 1024**3
        return 1

    kernel = SimpleNamespace(GlobalMemoryStatusEx=read)
    monkeypatch.setattr(hardware.sys, "platform", "win32")
    monkeypatch.setattr(hardware.ctypes, "windll", SimpleNamespace(kernel32=kernel), raising=False)
    assert auto.free_ram_gb() == 12
    assert budget.plan_phases({"model": 8, "vae": 4}).ok


def test_macos_reading_reaches_imagine(monkeypatch):
    report = ("Mach Virtual Memory Statistics: (page size of 16384 bytes)\n"
              "Pages free: 524288.\nPages inactive: 65536.\nPages wired down: 131072.")
    monkeypatch.setattr(hardware.sys, "platform", "darwin")
    monkeypatch.setattr(hardware, "command", lambda name, *_: str(16 * 1024**3)
                        if name == "sysctl" else report)
    assert auto.free_ram_gb() == 9
    assert budget.plan_phases({"model": 6}).ok


def test_container_limit_governs_selection_and_preflight(monkeypatch):
    files = {"meminfo": "MemTotal: 33554432 kB\nMemAvailable: 16777216 kB\n",
             "memory.max": str(8 * 1024**3), "memory.current": str(4 * 1024**3)}
    monkeypatch.setattr(hardware.sys, "platform", "linux")
    monkeypatch.setattr(hardware.Path, "is_file", lambda p: p.name in files)
    monkeypatch.setattr(hardware.Path, "read_text", lambda p, **_: files[p.name])
    assert auto.free_ram_gb() == 4
    assert not auto.fits(SimpleNamespace(size_gb=8), auto.free_ram_gb())
    assert not budget.plan_phases({"model": 8}).ok


def test_component_precedence_and_file_types(tmp_path):
    first, second = tmp_path / "магнитный", tmp_path / "ssd"
    (first / "vae/part.safetensors").mkdir(parents=True)
    checkpoint(first / "vae/00-part.safetensors", "decoder.x")
    checkpoint(first / "vae/part.gguf", "decoder.x")
    exact = checkpoint(second / "vae/美術/part.SFT", "decoder.x")
    engine = Engine("", [str(first), str(second)])
    assert engine.models_root == first
    assert engine.find_part("vae", "part") == str(exact)
    earlier = checkpoint(first / "vae/подкаталог/PART.safetensors", "decoder.x")
    assert engine.find_part("vae", "part") == str(earlier)
    assert Engine("", str(second)).find_part("vae", "part") == str(exact)
    assert Engine("", [str(second), str(first)]).find_part("vae", "part") == str(exact)
    assert not engine.find_part("vae", "")


def test_empty_roots_do_not_probe_working_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    checkpoint(tmp_path / "vae/part.sft", "decoder.x")
    assert not Engine("", "").find_part("vae", "part")


def test_download_preflight_matches_render(tmp_path):
    first, second = tmp_path / "a", tmp_path / "b"
    roots = [str(first), str(second)]
    shop = ShopMixin()
    shop._roots = lambda: roots
    checkpoint(first / "vae/qwenimagevae.gguf", "decoder.x")
    assert not shop._has_part("vae", "qwenimagevae")
    vae = checkpoint(second / "vae/中/QwenImageVAE_v10.safetensors", "decoder.x")
    assert shop._has_part("vae", "qwenimagevae")
    assert Engine("", roots).find_part("vae", "qwenimagevae") == str(vae)


def test_moss_assets_can_span_disks(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    adapter = checkpoint(a / "loras/辅助/moss_image_color_depth_control.sft", "x")
    geometry = checkpoint(b / "geometry_estimation/moge_3_vitl.safetensors", "x")
    editor = checkpoint(b / "loras/moss_image_edit_lora_v1.safetensors", "x")
    assert moss_control.parts((a, b)) == (str(adapter), str(geometry))
    assert edit.moss_lora((a, b)) == str(editor)
    assert edit.moss_lora(b) == str(editor)


def test_secondary_components_reach_real_worker(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    first, second = tmp_path / "первый диск", tmp_path / "second"
    path = checkpoint(first / "diffusion_models/model.safetensors", "model.diffusion_model.x")
    vae = checkpoint(first / "vae/set/qwenimagevae.sft", "decoder.x")
    text = checkpoint(second / "clip/夜/qwen3VL4BAbliteratedComfyui_v10.safetensors", "layers.x")
    comfy = tmp_path / "engine"
    venv.EnvBuilder(with_pip=False).create(comfy / "venv")
    (comfy / "main.py").touch()
    studio = ImagegenPlugin()
    studio.ctx = SimpleNamespace(cfg=SimpleNamespace(
        imagegen={"roots": [first.name, str(second)]}, comfyui={"workdir": str(comfy)}, locale="ru"))
    studio.dir = tmp_path / "profile"
    studio.log = logging.getLogger("studio")
    engine = studio._engine()
    request = Request("sky", model_path=str(path), base="Krea 2 Turbo", edit=True, reference="x")
    parts, reason = engine.parts_for(str(path), request.base)
    assert not reason and parts == {"whole": False, "vae": str(vae), "text": str(text)}
    assert engine.check(request).ok
    result = studio._run_worker(request, engine)
    # The edit check runs after both components have been found, before torch.
    assert not result["ok"] and "правка по указанию" in result["reason"], result
    text.unlink()
    result = studio._run_worker(request, engine)
    assert not result["ok"] and "нужен энкодер" in result["reason"], result


def test_imagine_uses_profile_selected_by_config(tmp_path, monkeypatch):
    from ely.kernel.config import Config

    monkeypatch.setenv("ELY_HOME", str(tmp_path / "other"))
    selected = tmp_path / "профиль 画像"
    selected.mkdir()
    config = selected / "ely.toml"
    config.write_text('[imagegen]\nroots = ["models"]\n', encoding="utf-8")
    cfg = Config.load(config)
    assert cfg.paths.home == selected
    plugin = object.__new__(ImagegenPlugin)
    plugin.ctx = SimpleNamespace(cfg=cfg, home=selected)
    assert plugin.comfy_root() == str(selected / "engines/ComfyUI")
    cfg.comfyui["workdir"] = str(tmp_path / "custom")
    assert plugin.comfy_root() == str(tmp_path / "custom")


def test_comparison_reads_xdg_config_and_keeps_data_root(tmp_path, monkeypatch):
    import runpy
    import sys
    from tools import ablate

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "path", sys.path.copy())
    monkeypatch.delenv("ELY_HOME", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "settings"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    settings = tmp_path / "settings/Elysium"
    data = tmp_path / "data/Elysium"
    settings.mkdir(parents=True)
    data.mkdir(parents=True)
    (data / "ely.toml").write_text('[imagegen]\nroots = ["stale"]\n')
    (settings / "ely.toml").write_text('[imagegen]\nroots = ["models"]\n')
    tool = runpy.run_path(ablate.__file__)
    assert tool["config"]() == (str(data / "engines/ComfyUI"), "models")


def test_worker_resolves_inputs_before_changing_directory(tmp_path, monkeypatch):
    from modules.studio.imagegen import worker

    monkeypatch.chdir(tmp_path)
    comfy = tmp_path / "движок 画像"
    venv.EnvBuilder(with_pip=False).create(comfy / ".venv")
    (comfy / "main.py").touch()
    assert not worker.runtime_problem(comfy.name, "en")
    request = Request("scene", model_path="models/ink.safetensors", reference="refs/front.png",
                      references=["refs/front.png", "refs/back.png"], mask="refs/mask.png",
                      hold="character", style_refs=["refs/style.png"], loras=[("ink", 0.8)],
                      lora_files={"ink": "models/adapter.safetensors"})
    monkeypatch.setattr(worker, "WORKER_CODE", """
import json, sys
from pathlib import Path
task = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
task.update(ok=True, cwd=str(Path.cwd()), prefix=sys.prefix)
Path(sys.argv[2]).write_text(json.dumps(task), encoding="utf-8")
""")
    result = worker.run_worker(request, comfy.name, ["models", "more"], "out", "")
    assert result["ok"], result
    assert result["cwd"] == result["comfy_root"] == str(comfy)
    assert result["prefix"] == str(comfy / ".venv")
    assert result["models_root"] == [str(tmp_path / x) for x in ("models", "more")]
    assert result["out_dir"] == str(tmp_path / "out")
    sent = result["request"]
    assert sent["model_path"] == str(tmp_path / "models/ink.safetensors")
    assert sent["reference"] == str(tmp_path / "refs/front.png")
    assert sent["references"] == [sent["reference"], str(tmp_path / "refs/back.png")]
    assert sent["style_refs"] == [str(tmp_path / "refs/style.png")]
    assert sent["mask"] == str(tmp_path / "refs/mask.png")
    assert sent["lora_files"] == {"ink": str(tmp_path / "models/adapter.safetensors")}
    assert sent["loras"] == [["ink", 0.8]] and sent["hold"] == "character"
    assert request.model_path == "models/ink.safetensors"
    assert request.references[0] == "refs/front.png"


@pytest.mark.parametrize("has_encoder", [False, True])
def test_comics_training_finds_its_own_engine_and_all_libraries(tmp_path, monkeypatch, has_encoder):
    from modules.studio.imagegen.comics import training

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PYTHONPATH", raising=False)
    home = tmp_path / "профиль"
    refs = [home / "comics" / f"{i}.png" for i in range(3)]
    refs[0].parent.mkdir(parents=True)
    for ref in refs:
        ref.touch()
    first, second = tmp_path / "weights", tmp_path / "другой диск"
    model = checkpoint(first / "diffusion_models/pen.safetensors", "model.diffusion_model.x")
    checkpoint(first / "vae/qwenimagevae.safetensors", "decoder.x")
    if has_encoder:
        checkpoint(second / "clip/夜/qwen3VL4BAbliteratedComfyui_v10.safetensors", "layers.x")
    comfy = tmp_path / "comfy"
    venv.EnvBuilder(with_pip=False).create(comfy / "venv")
    # Stop precisely at the heavyweight boundary, after resolving the actual components.
    for name in ("torch", "numpy"):
        (comfy / f"{name}.py").write_text(
            'import sys\nassert "ely.core.quiet" in sys.modules\nraise RuntimeError("training backend reached")'
        )
    source = SimpleNamespace(kind="diffusion_models", base="Krea 2", path=str(model.relative_to(tmp_path)))
    engine = Engine(str(comfy), [first.name, second.name], home / "out")
    studio = SimpleNamespace(ctx=SimpleNamespace(home=home), _engine=lambda: engine,
                             _entry_of=lambda name: source, registry=Registry(home / "registry.json"))
    with pytest.raises(ValueError, match="train.log"):
        training.train(studio, dict(model="pen", caption="ink", refs=refs, steps=1))
    log, = (home / "comics/training").glob("*/train.log")
    message = log.read_text(encoding="utf-8")
    expected = "training backend reached" if has_encoder else "нужен энкодер"
    assert expected in message.strip().splitlines()[-1], message
    assert not studio.registry.entries and not list(first.rglob("Comics-*"))


@pytest.mark.parametrize("case", ["new", "save_error", "missing_library", "duplicates", "empty"])
def test_comic_adapter_is_registered_only_after_saving(tmp_path, monkeypatch, case):
    from pathlib import Path
    from modules.studio.imagegen.comics import training

    home = tmp_path / "profile"
    refs = [home / "comics" / f"{n}.png" for n in range(3)]
    refs[0].parent.mkdir(parents=True)
    for path in refs:
        path.touch()
    library = tmp_path / "adapters"
    if case != "missing_library":
        library.mkdir()
    if case == "save_error":
        (library / "loras").mkdir()
    engine = Engine(str(tmp_path), [str(library)], home / "out")
    source = SimpleNamespace(kind="diffusion_models", base="Krea 2", path=str(tmp_path / "model"))
    registry = Registry(home / "registry.json")
    studio = SimpleNamespace(ctx=SimpleNamespace(home=home), _engine=lambda: engine,
                             _entry_of=lambda name: source, registry=registry)
    data = dict(model="pen", caption="ink, drawing", refs=refs, steps=1)

    def complete(command, *, cwd, **kwargs):
        assert case not in {"missing_library", "duplicates"}
        if case == "empty":
            (cwd / "weights").touch()
        else:
            checkpoint(cwd / "weights", "lora.weight")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(training.subprocess, "run", complete)
    if case == "new":
        destination, _ = training.train(studio, data)
        assert Path(destination).parent == library / "loras"
        restored = Registry(registry.path)
        restored.load()
        entry, = restored.entries
        assert entry.path == destination and entry.triggers == ["ink"]
        assert Path(entry.path).stat().st_size > 0
    else:
        if case == "duplicates":
            data["refs"] = refs * 9
        if case == "save_error":
            def full_disk():
                raise OSError("disk full")
            monkeypatch.setattr(registry, "save", full_disk)
        with pytest.raises(OSError if case == "save_error" else ValueError):
            training.train(studio, data)
        assert not registry.entries and not registry.path.exists()
        assert not list(library.rglob("Comics-*"))
        if case == "save_error":
            assert any((home / "comics/training").glob("*/weights"))
