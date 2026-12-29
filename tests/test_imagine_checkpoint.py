"""A managed Imagine install should use its selected local checkpoint immediately."""

import json
import struct
from contextlib import closing

import pytest

import install
from ely.app import App
from ely.kernel.config import Config


def write_model(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    header = json.dumps({
        "__metadata__": {"ss_base_model_version": "SDXL"},
        "model.diffusion_model.test": {"dtype": "F32", "shape": [1], "data_offsets": [0, 4]},
    }).encode()
    header += b" " * (-len(header) % 8)
    path.write_bytes(struct.pack("<Q", len(header)) + header + bytes(4))
    return path


@pytest.fixture
def target(tmp_path, monkeypatch):
    root = tmp_path / "ComfyUI"
    for rel in ("main.py", "venv/bin/python", "venv/Scripts/python.exe",
                "custom_nodes/ComfyUI-GGUF/nodes.py", "custom_nodes/ddrk-omega-sampler/ddrk_omega/sampler.py"):
        file = root / rel
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("fixture")
        file.chmod(0o755)
    home = tmp_path / "New profile"
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("ELY_HOME", str(home))
    monkeypatch.syspath_prepend(str(home))
    monkeypatch.setattr(install, "probe", lambda *a: True)
    args = ["--model", "fixture", "--yes", "--home", str(home), "--search-root", str(tmp_path),
            "--modules", "core,imagine", "--channels", "web", "--checkpoint"]
    return root / "models", home, args


@pytest.mark.parametrize("mode", ["filename", "absolute", "nested", "standalone"])
def test_managed_checkpoint_reaches_the_drawing_tool(target, monkeypatch, mode):
    models, home, args = target
    name = "夜景.safetensors"
    folder = "diffusion_models" if mode == "standalone" else "checkpoints"
    rel = "landscapes/" + name if mode == "nested" else name
    path = write_model(models / folder / rel)
    request = str(path) if mode == "absolute" else rel
    assert install.main([*args, request]) == 0
    with closing(App(Config.load(home / "ely.toml"))) as app:
        studio = app.registry.plugins["imagegen"].instance
        engine = app.registry.plugins["comfyui"].instance
        assert [(e.path, e.name, e.kind, e.base) for e in studio.registry.models()] == [
            (str(path), name, folder, "SDXL")
        ]
        assert studio._chosen_model("") == (name, False)
        assert engine._chosen_model("") == name
        calls = []
        monkeypatch.setattr(studio, "imagine_draw", lambda **kw: calls.append(kw) or "ok")
        assert engine._maybe_imagine("A valley", "", 23, "", name) == "ok"
        assert calls[0]["model"] == name
        app.store.set_user_setting("global", "draw_backend", "comfy")
        app.store.set_user_setting("global", "draw_model", "Manual")
        studio.registry.entries[0].title = "Curated"
        studio.registry.save()
    with closing(App(Config.load(home / "ely.toml"))) as app:
        studio = app.registry.plugins["imagegen"].instance
        engine = app.registry.plugins["comfyui"].instance
        assert [e.title for e in studio.registry.models()] == ["Curated"]
        assert studio._chosen_model("")[0] == engine._chosen_model("") == "Manual"
        assert engine._maybe_imagine("A valley", "", 23, "") is None


@pytest.mark.parametrize("case", ["missing", "bad", "outside", "ambiguous", "symlink", "lora"])
def test_unsafe_or_ambiguous_selection_stops_before_installing(target, case):
    models, home, args = target
    name = "trial.safetensors"
    path = models / "checkpoints" / name
    if case == "bad":
        write_model(path).write_bytes(b"bad")
    elif case == "outside":
        name = str(write_model(models.parent / name))
    elif case == "ambiguous":
        write_model(path)
        write_model(models / "diffusion_models" / name)
    elif case == "symlink":
        path.parent.mkdir(parents=True)
        try:
            path.symlink_to(write_model(models.parent / name))
        except OSError:
            pytest.skip("Symbolic links unavailable")
    elif case == "lora":
        name = str(write_model(models / "loras" / name))
    assert install.main([*args, name]) == 2
    assert not home.exists()


@pytest.mark.parametrize("case", ["encoder", "no-data", "broken-offsets"])
def test_checkpoint_must_contain_diffusion_weights(target, case):
    models, home, args = target
    path = write_model(models / "checkpoints/fake.safetensors")
    body = path.read_bytes()
    if case == "encoder":
        body = body.replace(b"model.diffusion_model.test", b"cond_stage_model.test".ljust(26, b"_"))
    elif case == "no-data":
        body = body[:-4]
    else:
        body = body.replace(b"[0, 4]", b"[0, 9]")
    path.write_bytes(body)
    assert install.main([*args, path.name]) == 2
    assert not home.exists()


@pytest.mark.parametrize("lang", ["en", "ja", "zh", "ru"])
def test_managed_image_wizard_accepts_local_choice(target, monkeypatch, lang):
    from ely.i18n import pack

    _, home, _ = target
    seen = []

    def ask(label, default=""):
        if ".safetensors" in label:
            seen.append(label)
            return "chosen.safetensors"
        return default

    monkeypatch.setattr(install, "ask", ask)
    monkeypatch.setattr(install, "yes", lambda *_: False)
    monkeypatch.setattr(install.wizard, "discover", lambda: [])
    monkeypatch.setenv("ELY_CIVITAI_TOKEN", "fixture")
    cfg = install.options(["--home", str(home), "--locale", lang, "--modules", "core,imagine", "--model", "fixture"])
    assert cfg.checkpoint == "chosen.safetensors"
    assert seen == [pack(lang)["setup"]["checkpoint_select"]]
    assert not home.exists()
