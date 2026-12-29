"""Resolve Qwen Image assets across configured libraries without loading a GPU."""

from modules.studio.imagegen import qwen21
from modules.studio.imagegen.engine import Engine
from modules.studio.imagegen.registry import Registry


def asset(path, content=b"weights"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def test_qwen_split_libraries_use_exact_components_in_order(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    first, second = tmp_path / "первый диск", tmp_path / "library"
    roots = [first.name, str(second)]
    comfy = tmp_path / "ComfyUI"
    asset(comfy / "custom_nodes/ComfyUI-GGUF/nodes.py")
    model = asset(second / "diffusion_models" / qwen21.MODEL, b"GGUF")
    encoder = asset(first / "clip/共有" / qwen21.TEXT)
    vae = asset(second / "vae/配布" / qwen21.VAE)
    asset(first / "vae" / ("backup-" + qwen21.VAE))
    asset(second / "text_encoders" / qwen21.TEXT)
    engine = Engine(str(comfy), roots)
    monkeypatch.chdir(comfy)
    parts, reason = engine.parts_for(str(model), qwen21.BASE)
    assert not reason
    assert parts == {"whole": False, "text": str(encoder), "vae": str(vae)}
    vae.unlink()
    missing, reason = engine.parts_for(str(model), qwen21.BASE)
    assert not missing and qwen21.VAE in reason


def test_qwen_nested_model_is_registered_once_across_restarts(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    first, second = tmp_path / "первый диск", tmp_path / "library"
    model = asset(first / "diffusion_models/画像" / qwen21.MODEL, b"GGUF")
    asset(second / "diffusion_models" / qwen21.MODEL, b"GGUF")
    registry = Registry(tmp_path / "index.json")
    qwen21.register(registry, [first.name, second.name])
    registry.save()
    restored = Registry(registry.path)
    assert restored.load() == 1
    qwen21.register(restored, [first.name, second.name])
    monkeypatch.chdir(second)
    assert [entry.path for entry in restored.models()] == [str(model)]


def test_qwen_worker_receives_all_libraries_and_rejects_bad_weights(
    tmp_path, monkeypatch
):
    import logging
    import venv
    from types import SimpleNamespace

    from modules.studio.imagegen.engine import Request
    from modules.studio.imagegen.plugin import ImagegenPlugin

    monkeypatch.chdir(tmp_path)
    first, second = tmp_path / "первый", tmp_path / "別のライブラリ"
    model = asset(first / "diffusion_models/portrait" / qwen21.MODEL, b"BROKEN")
    encoder = asset(second / "text_encoders/語" / qwen21.TEXT)
    asset(first / "vae" / qwen21.VAE)
    comfy = tmp_path / "ComfyUI"
    venv.EnvBuilder(with_pip=False).create(comfy / "venv")
    asset(comfy / "main.py", b"")
    asset(comfy / "custom_nodes/ComfyUI-GGUF/nodes.py", b"")
    studio = ImagegenPlugin()
    studio.log = logging.getLogger("studio")
    studio.dir = tmp_path / "profile"
    studio.ctx = SimpleNamespace(
        cfg=SimpleNamespace(
            locale="ru",
            imagegen={"roots": [first.name, second.name]},
            comfyui={"workdir": comfy.name},
        )
    )
    engine = studio._engine()
    request = Request("lighthouse", model_path=str(model), base=qwen21.BASE)
    result = studio._run_worker(request, engine)
    assert not result["ok"] and "заголовок" in result["reason"], result
    encoder.unlink()
    result = studio._run_worker(request, engine)
    assert not result["ok"] and qwen21.TEXT in result["reason"], result


def test_qwen_legacy_layout_keeps_the_engine_separate(tmp_path):
    model = asset(tmp_path / "diffusion_models" / qwen21.MODEL, b"GGUF")
    text = asset(tmp_path / "text_encoders" / qwen21.TEXT)
    vae = asset(tmp_path / "vae" / qwen21.VAE)
    node = "custom_nodes/ComfyUI-GGUF/nodes.py"
    asset(tmp_path / node)
    comfy = tmp_path / "engine"
    parts, reason = qwen21.parts(model, comfy)
    assert not parts and "ComfyUI-GGUF" in reason
    asset(comfy / node)
    parts, reason = qwen21.parts(model, comfy)
    assert not reason and parts == {"whole": False, "text": str(text), "vae": str(vae)}


def test_registered_model_keeps_its_original_siblings(tmp_path):
    library = tmp_path / "old-import"
    model = asset(library / "diffusion_models" / qwen21.MODEL, b"GGUF")
    text = asset(library / "text_encoders" / qwen21.TEXT)
    vae = asset(library / "vae" / qwen21.VAE)
    comfy = tmp_path / "engine"
    asset(comfy / "custom_nodes/ComfyUI-GGUF/nodes.py")
    engine = Engine(str(comfy), str(tmp_path / "active-library"))
    parts, reason = engine.parts_for(str(model), qwen21.BASE)
    assert not reason and parts == {"whole": False, "text": str(text), "vae": str(vae)}
    vae.rename(library / "vae" / ("backup-" + qwen21.VAE))
    assert qwen21.VAE in engine.parts_for(str(model), qwen21.BASE)[1]


def test_incomplete_qwen_does_not_displace_a_working_editor(tmp_path, monkeypatch):
    import logging
    import venv
    from types import SimpleNamespace

    from test_imagine_components import checkpoint

    from modules.studio.imagegen.plugin import ImagegenPlugin
    from modules.studio.imagegen.registry import Entry
    from modules.studio.imagegen.studio import STUDIO_SCOPE

    root = tmp_path / "models"
    venv.EnvBuilder(with_pip=False).create(tmp_path / "venv")
    asset(tmp_path / "main.py")
    asset(tmp_path / "custom_nodes/ComfyUI-GGUF/nodes.py")
    asset(root / "diffusion_models" / qwen21.MODEL, b"GGUF")
    asset(root / "vae" / qwen21.VAE)
    moss = checkpoint(
        root / "diffusion_models/sky.safetensors",
        "model.diffusion_model.x",
        "cond_stage_model.y",
        "first_stage_model.z",
    )
    adapter = asset(root / "loras/moss_image_edit_lora_rank_64_bf16.safetensors")
    source = asset(tmp_path / "source.png")
    cfg = SimpleNamespace(
        paths=SimpleNamespace(home=tmp_path),
        locale="ru",
        imagegen={"roots": [str(root)], "comfy_root": str(tmp_path)},
    )
    store = SimpleNamespace(
        user_setting=lambda scope, key, default: default,
        set_user_setting=lambda *args: None,
    )
    studio = ImagegenPlugin()
    studio.setup(
        SimpleNamespace(
            cfg=cfg, home=tmp_path, store=store, log=logging.getLogger("test")
        )
    )
    studio.registry.entries.append(
        Entry(str(moss), moss.name, "diffusion_models", base="MOSS Image")
    )
    calls = []

    def record(request, engine):
        calls.append(request)
        return {"ok": False, "reason": "test", "trace": []}

    def draw(model, **extra):
        return studio._draw_in(
            STUDIO_SCOPE,
            "admin",
            prompt="Repaint the door",
            model=model,
            edit=True,
            reference=str(source),
            **extra,
        )[1]

    monkeypatch.setattr(studio, "_run_worker", record)
    try:
        message = draw(moss.name)
        assert len(calls) == 1, message
        assert (
            calls[0].model_path == str(moss) and (str(adapter), 1.0) in calls[0].loras
        )
        assert qwen21.TEXT in draw(qwen21.MODEL)
        assert qwen21.TEXT in draw(
            moss.name, references=[str(source), str(asset(tmp_path / "b.png"))]
        )
        assert len(calls) == 1
        asset(root / "clip/shared" / qwen21.TEXT)
        draw(moss.name)
        assert len(calls) == 2 and calls[-1].base == qwen21.BASE
    finally:
        studio.teardown()


def test_qwen_disconnected_drive_does_not_crash_setup_or_preflight(
    tmp_path, monkeypatch
):
    from pathlib import Path

    root = tmp_path / "removable"
    model = asset(root / "diffusion_models" / qwen21.MODEL, b"GGUF")
    asset(root / "text_encoders" / qwen21.TEXT)
    asset(root / "vae" / qwen21.VAE)
    asset(tmp_path / "custom_nodes/ComfyUI-GGUF/nodes.py")
    registry = Registry(tmp_path / "index.json")
    engine = Engine(str(tmp_path), root)
    original = Path.open

    def unplugged(path, *args, **kwargs):
        if path == model:
            raise OSError("device unavailable")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", unplugged)
    parts, reason = engine.parts_for(str(model), qwen21.BASE)
    assert not parts and qwen21.MODEL in reason

    original_find = qwen21._asset

    def disconnect(*args):
        found = original_find(*args)
        model.unlink()
        return found

    monkeypatch.setattr(qwen21, "_asset", disconnect)
    qwen21.register(registry, [root])
    assert not registry.models()


def test_unreadable_first_library_does_not_hide_a_complete_second_one(
    tmp_path, monkeypatch
):
    import errno
    import os

    first, second = tmp_path / "offline", tmp_path / "local"
    stale = asset(first / "diffusion_models" / qwen21.MODEL, b"GGUF")
    model = asset(second / "diffusion_models" / qwen21.MODEL, b"GGUF")
    text = asset(second / "text_encoders" / qwen21.TEXT)
    vae = asset(second / "vae" / qwen21.VAE)
    asset(tmp_path / "custom_nodes/ComfyUI-GGUF/nodes.py")
    engine = Engine(str(tmp_path), [str(first), str(second)])
    registry = Registry(tmp_path / "index.json")
    asset(first / "vae" / qwen21.VAE)
    real_stat, real_scan = os.stat, os.scandir

    def offline(fn):
        def checked(path, *args, **kwargs):
            if str(path).startswith(str(first) + os.sep):
                raise OSError(errno.EIO, "device failed")
            return fn(path, *args, **kwargs)

        return checked

    monkeypatch.setattr(os, "stat", offline(real_stat))
    monkeypatch.setattr(os, "scandir", offline(real_scan))
    qwen21.register(registry, [first, second])
    assert [entry.path for entry in registry.models()] == [str(model)]
    parts, reason = engine.parts_for(str(model), qwen21.BASE)
    assert not reason and parts == {"whole": False, "text": str(text), "vae": str(vae)}
    parts, reason = engine.parts_for(str(stale), qwen21.BASE)
    assert not parts and stale.name in reason


def test_unreadable_weight_does_not_block_another_library(tmp_path, monkeypatch):
    import errno
    import os

    from modules.studio.imagegen.paths import find_weight

    first, second = tmp_path / "offline", tmp_path / "local"
    broken = asset(first / "vae/decoder.safetensors")
    working = asset(second / "vae/decoder.safetensors")
    real_stat = os.stat

    def stat(path, *args, **kwargs):
        if path == broken:
            raise OSError(errno.EIO, "device failed")
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", stat)
    assert find_weight([str(first), str(second)], "vae", "decoder") == str(working)


def test_legacy_qwen_vae_name_agrees_in_shop_and_engine(tmp_path):
    from modules.studio.imagegen.shop import ShopMixin

    first, second = tmp_path / "old", tmp_path / "new"
    roots = [str(first), str(second)]
    shop = ShopMixin()
    shop._roots = lambda: roots
    engine = Engine("", roots)
    asset(first / "vae" / qwen21.VAE)
    asset(first / "vae/qwen_image_vae.gguf")
    assert not shop._has_part("vae", "qwenimagevae")
    assert not engine.find_part("vae", "qwenimagevae")
    legacy = asset(second / "vae/旧/Qwen_Image_VAE.safetensors")
    assert shop._has_part("vae", "qwenimagevae")
    assert engine.find_part("vae", "qwenimagevae") == str(legacy)
    assert not engine.find_part("text_encoders", "qwenimagevae")
    preferred = asset(first / "vae/qwenimagevae.sft")
    assert engine.find_part("vae", "qwenimagevae") == str(preferred)
