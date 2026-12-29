"""Train a character adapter on project assets and verify weights before registration."""
import json
import secrets
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def train(studio, data):
    import ely
    from ely.core.heavy import heavy_job
    from ely.core.refusal import CHILD_ART, minor_in_art

    from ..parts import tensor_names
    from ..registry import Entry
    from ..worker import venv_python
    engine = studio._engine()
    source = studio._entry_of(str(data.get("model", "")))
    if not source or source.base not in ("Krea 2", "MOSS Image", "Anima") or source.kind != "diffusion_models":
        raise ValueError("Для обучения выбери раздельную модель Krea 2, MOSS Image или Anima")
    caption = str(data["caption"]).strip()
    if child := minor_in_art(caption):
        raise ValueError(CHILD_ART.format(child))
    home = Path(studio.ctx.home)
    refs = data.get("refs")
    if not isinstance(refs, list) or not 3 <= len(refs) <= 24 or not caption:
        raise ValueError("Для обучения нужны описание и 3–24 разных рисунка")
    files = [Path(p).resolve(strict=True) for p in refs]
    if len(set(files)) != len(files):
        raise ValueError("Для обучения нужны описание и 3–24 разных рисунка")
    for p in files:
        if not p.is_file() or not p.is_relative_to(home.resolve() / "comics") or p.suffix not in (".png", ".jpeg", ".webp"):
            raise ValueError("Образцы должны быть в проекте")
    if not engine.model_roots or not engine.models_root.is_dir():
        raise ValueError("Для обучения укажи каталог моделей Imagine")
    directory = engine.models_root / "loras"
    directory.mkdir(exist_ok=True)
    key = "Comics-" + secrets.token_hex(6)
    work = home / "comics" / "training" / key
    work.mkdir(parents=True)
    roots = [str(root) for root in engine.model_roots]
    comfy = str(Path(engine.comfy_root).absolute())
    opts = {
        "comfy": comfy, "root": roots[0] if len(roots) == 1 else roots,
        "refs": list(map(str, files)), "base": source.base,
        "model": str(Path(source.path).absolute()), "caption": caption,
        "steps": max(1, min(500, int(data["steps"]))),
    }
    (work / "params.json").write_text(json.dumps(opts, ensure_ascii=False), encoding="utf-8")
    dest = directory / (key + ".safetensors")
    if dest.exists() or dest.is_symlink():
        raise FileExistsError(dest)
    core = Path(ely.__file__).resolve().parents[1]
    command = [venv_python(comfy), "-I", "-B", str(Path(__file__).resolve()), str(core)]
    with heavy_job(home, "Обучение LoRA персонажа"):
        with (work / "train.log").open("w") as log:
            result = subprocess.run(command, cwd=work, stdout=log, stderr=subprocess.STDOUT, timeout=7200)
        weights = work / "weights"
        if result.returncode or not tensor_names(weights):
            raise ValueError(f"Обучение не завершено. Журнал {work / 'train.log'}")
        entry = Entry(path=str(dest), name=dest.name, kind="loras", title=key, base=source.base,
                      size_gb=weights.stat().st_size / 2**30, triggers=[caption.split(",")[0]])
        with tempfile.TemporaryDirectory(dir=directory) as stage:
            temp = Path(stage) / "adapter.part"
            shutil.copyfile(weights, temp)
            temp.replace(dest)
        registry = studio.registry
        registry.entries.append(entry)
        try:
            registry.save()
        except Exception:
            # Keep the original training output for recovery, but no phantom library entry.
            registry.entries.remove(entry)
            dest.unlink(missing_ok=True)
            raise
    return str(dest), "Готово"


def run():
    cfg = json.loads(Path("params.json").read_text(encoding="utf-8"))
    # Load the caller's core and this copy of Imagine, even for a separately installed plugin.
    import types
    sys.path.insert(0, sys.argv[1])
    plugin = types.ModuleType("_ely_imagegen")
    plugin.__path__ = [str(Path(__file__).resolve().parents[1])]
    sys.modules[plugin.__name__] = plugin
    from _ely_imagegen.engine import Engine, _to_cpu, clip_type_for, free_memory

    engine = Engine(cfg["comfy"], cfg["root"], Path.cwd(), log=print)
    parts, error = engine.parts_for(cfg["model"], cfg["base"])
    if not parts.get("vae") or not parts.get("text"):
        raise ValueError(error or "Нужны внешние VAE и энкодер")
    sd, _, utils, _ = engine._load_comfy()
    import numpy as np
    import torch
    from comfy_extras.nodes_train import TrainLoraNode, adapter_maps
    from PIL import Image, ImageOps
    from safetensors.torch import save_file

    with torch.no_grad():
        clip = sd.load_clip(ckpt_paths=[parts["text"]], clip_type=clip_type_for(cfg["base"], sd.CLIPType))
        cond = _to_cpu(clip.encode_from_tokens_scheduled(clip.tokenize(cfg["caption"])))
        del clip
        free_memory()
        vae = sd.VAE(sd=utils.load_torch_file(parts["vae"]))
        samples = []
        for path in cfg["refs"]:
            with Image.open(path) as im:
                square = ImageOps.pad(im.convert("RGB"), (448, 448), color="white")
                pixels = torch.from_numpy(np.array(square).astype("float32") / 255.)[None]
                samples.append({"samples": vae.encode(pixels).cpu()})
        del vae
        free_memory()
    model = sd.load_diffusion_model(cfg["model"])
    algorithm = next(k for k in adapter_maps if k.lower() == "lora")
    result = TrainLoraNode.execute([model], samples, [cond], [1], [cfg["steps"]], [1], [.0001],
                                   [4], ["AdamW"], ["MSE"], [117], ["none"], ["fp32"], [False],
                                   [algorithm], [True], [1], [True], ["[None]"], [False], [True])
    weights = {k: v.cpu().contiguous() for k, v in result[0].items()}
    if not weights or not all(torch.isfinite(v).all() for v in weights.values()):
        raise RuntimeError("Непригодные веса")
    save_file(weights, "weights")


if __name__ == "__main__":
    run()
