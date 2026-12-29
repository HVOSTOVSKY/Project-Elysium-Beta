"""Train a character adapter on project assets and verify weights before registration."""
import json
import secrets
import subprocess
import sys
from pathlib import Path


def train(studio, data):
    from ely.core.heavy import heavy_job
    from ely.core.refusal import CHILD_ART, minor_in_art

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
    files = [Path(p).resolve(strict=True) for p in data["refs"]]
    if not 3 <= len(set(files)) <= 24 or not caption:
        raise ValueError("Для обучения нужны описание и 3–24 разных рисунка")
    for p in files:
        if not p.is_relative_to(home.resolve() / "comics") or p.suffix not in (".png", ".jpeg", ".webp"):
            raise ValueError("Образцы должны быть в проекте")
    key = "Comics-" + secrets.token_hex(6)
    work = home / "comics" / "training" / key
    work.mkdir(parents=True)
    opts = {"comfy": str(engine.comfy_root), "root": str(engine.models_root), "refs": list(map(str, files)),
                "base": source.base, "model": source.path, "caption": caption, "steps": max(1, min(500, int(data["steps"])))}
    (work / "params.json").write_text(json.dumps(opts, ensure_ascii=False), encoding="utf-8")
    dest = Path(engine.models_root) / "loras" / (key + ".safetensors")
    with heavy_job(home, "Обучение LoRA персонажа"):
        with (work / "train.log").open("w") as log:
            result = subprocess.run([venv_python(str(engine.comfy_root)), str(Path(__file__).resolve())],
                                    cwd=work, stdout=log, stderr=subprocess.STDOUT, timeout=7200)
        temp = dest.with_suffix(".part")
        if result.returncode or not (work / "weights").is_file():
            raise ValueError(f"Обучение не завершено. Журнал {work / 'train.log'}")
        import shutil
        shutil.copyfile(work / "weights", temp)
        temp.replace(dest)
        entry = Entry(path=str(dest), name=dest.name, kind="loras", title=key, base=source.base,
                      size_gb=dest.stat().st_size / 2**30, triggers=[caption.split(",")[0]])
        studio.registry.entries.append(entry)
        studio.registry.save()
    return str(dest), "Готово"


def run():
    cfg = json.loads(Path("params.json").read_text(encoding="utf-8"))
    profile = Path(__file__).resolve().parents[3]
    sys.path[:0] = [cfg["comfy"], str(profile / "lib"), str(profile / "plugins")]
    import numpy as np
    import torch
    from imagegen.engine import Engine, _to_cpu, clip_type_for, free_memory
    from PIL import Image, ImageOps
    from safetensors.torch import save_file
    engine = Engine(cfg["comfy"], cfg["root"], Path.cwd(), log=print)
    sd, _, utils, _ = engine._load_comfy()
    from comfy_extras.nodes_train import TrainLoraNode, adapter_maps
    parts, error = engine.parts_for(cfg["model"], cfg["base"])
    if not parts or not parts.get("vae"):
        raise ValueError(error or "Нужен внешний VAE")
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
