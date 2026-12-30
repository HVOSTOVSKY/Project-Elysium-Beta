"""Run Pixal3D MV inside an isolated job directory."""

import gc
import json
import math
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import portable
import torch
import torch.nn.functional as F
from PIL import Image, ImageOps
from quality import geometry, report, sampling, silhouette
from safetensors.torch import load_file
from surface import preview, recover, surface

ANGLES = {"front": 0, "left": 90, "back": 180, "right": -90}


def progress(text):
    print(
        time.strftime("%T"),
        text,
        "peak MiB",
        torch.cuda.max_memory_allocated() // 2**20,
        flush=True,
    )
    Path("progress.txt").write_text(text)


def frame(path, size, checks=None):
    with Image.open(path) as file:
        image = ImageOps.exif_transpose(file).convert("RGBA")
    rgba = np.array(image)
    if rgba[:, :, 3].min() == 255:
        white = (rgba[:, :, :3].min(2) >= 243).astype(np.uint8)
        _, ids = cv2.connectedComponents(white)
        border = np.unique(np.concatenate((ids[0], ids[-1], ids[:, 0], ids[:, -1])))
        rgba[np.isin(ids, border[border != 0]), 3] = 0
        image = Image.fromarray(rgba)
    box = image.getchannel("A").point(lambda x: 255 if x > 32 else 0).getbbox()
    if box is None:
        raise ValueError(f"Empty view {path}")
    if checks is not None:
        checks[Path(path).stem] = silhouette(image.getchannel("A"))
    obj = image.crop(box)
    side = round(size * 0.885)
    obj = ImageOps.contain(obj, (side, side), method=Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", (size, size))
    canvas.paste(obj, ((size - obj.width) // 2, (size - obj.height) // 2), obj)
    return torch.from_numpy(np.array(canvas)).permute(2, 0, 1).float() / 255


def views(files, size, checks=None):
    distance = 3.119205
    poses, images = [], []
    for name, file in files.items():
        angle = math.radians(ANGLES[name])
        c, s = math.cos(angle), math.sin(angle)
        poses.append(
            [
                [c, 0, s, distance * s],
                [s, 0, -c, -distance * c],
                [0, 1, 0, 0],
                [0, 0, 0, 1],
            ]
        )
        images.append(frame(file, size, checks))
    return (
        torch.stack(images)[None].cuda(),
        torch.full((1, len(files)), math.radians(20), device="cuda"),
        torch.full((1, len(files)), distance, device="cuda"),
        torch.ones(1, device="cuda"),
        torch.tensor([poses], device="cuda"),
    )


def release():
    gc.collect()
    torch.cuda.empty_cache()


def features(engine, files, grid, coords, checks=None):
    from pixal3d.modules.sparse import SparseTensor
    from pixal3d.trainers.flow_matching.mixins.image_conditioned_proj import (
        DinoV3ProjMultiViewFeatureExtractor,
    )

    class Extractor(DinoV3ProjMultiViewFeatureExtractor):
        def extract_features(self, image):
            if hasattr(self.model, "layer"):
                return super().extract_features(image)
            outputs = []
            for view in image.split(1):
                x = self.model.embeddings(view)
                emb = self.model.rope_embeddings(view)
                out = self.model.model(x, emb).last_hidden_state
                outputs.append(F.layer_norm(out, out.shape[-1:]))
            return torch.cat(outputs)

    size = 1024 if grid == 64 else 512
    extractor = Extractor(
        model_name=str(engine / "weights/dino"),
        image_size=size,
        grid_resolution=grid,
        use_naf_upsample=coords is not None,
        naf_target_size=512,
        multiview_fusion="average",
    )
    if coords is not None:
        extractor.naf_model = portable.load_naf(engine)
        points = extractor.proj_grid.grid_points.reshape(grid, grid, grid, 3)
        extractor.proj_grid.grid_points = points[tuple(coords[:, 1:].long().cpu().T)]
    global_features, projected = extractor.eval().cuda()(*views(files, size, checks))
    extractor.cpu()
    if coords is None:
        neg = torch.zeros_like(projected)
    else:
        projected = SparseTensor(feats=projected[0], coords=coords)
        neg = projected.replace(torch.zeros_like(projected.feats))
    return {
        "cond": {"global": global_features, "proj": projected},
        "neg_cond": {"global": torch.zeros_like(global_features), "proj": neg},
    }


def component(weights, config, key):
    from pixal3d import models
    from pixal3d.models.sc_vaes.sparse_unet_vae import SparseUnetVaeDecoder

    path = weights / config["models"][key]
    spec = json.loads(path.with_suffix(".json").read_text())
    args = spec["args"]
    if key == "shape_slat_decoder":
        args.pop("resolution")
        model = SparseUnetVaeDecoder(7, **args)
    else:
        if "flow_model" in key and not torch.cuda.is_bf16_supported(
            including_emulation=False
        ):
            args["dtype"] = "float32" if key.startswith("shape_") else "float16"
        model = getattr(models, spec["name"])(**args)
    model.load_state_dict(
        load_file(str(path.with_suffix(".safetensors")), device="cpu")
    )
    return model.eval()


def load_flow(model):
    if model.dtype != torch.float32:
        return model.cuda()

    def upload(block, inputs):
        block.cuda()

    def offload(block, inputs, output):
        block.cpu()

    for name, child in model.named_children():
        if name != "blocks":
            child.cuda()
    for index, block in enumerate(model.blocks):
        if index < 18:
            block.cuda()
        else:
            block.register_forward_pre_hook(upload)
            block.register_forward_hook(offload)
    return model


def sample(engine, config, job, coords=None, size=512, *, checks=None):
    from pixal3d.modules.sparse import SparseTensor
    from pixal3d.pipelines import samplers

    if coords is None:
        grid, stage, suffix = 16, "sparse_structure", ""
        noise = torch.randn(1, 8, 16, 16, 16).cuda()
    else:
        grid, stage, suffix = size // 16, "shape_slat", f"_{size}"
        if not 0 < len(coords) <= 32000:
            raise ValueError(
                f"Unexpected grid size ({len(coords)} cells). Check the background and views."
            )
        noise = SparseTensor(feats=torch.randn(len(coords), 32).cuda(), coords=coords)
    progress(f"Matching views · {grid}³")
    cond = features(engine, job["views"], grid, coords, checks)
    release()
    progress(
        "Building volume"
        if coords is None
        else f"Refining shape · {size} · {len(coords)}"
    )
    model = component(engine / "weights", config, stage + "_flow_model" + suffix)
    spec = config[stage + "_sampler"]
    sampler = getattr(samplers, spec["name"])(**spec["args"])
    latent = sampler.sample(
        load_flow(model), noise, **cond, **sampling(spec, job, coords is not None), verbose=True
    ).samples
    model.cpu()
    if not torch.isfinite(latent if coords is None else latent.feats).all():
        raise ValueError(f"Numerical overflow during {stage}")
    if coords is None:
        return latent
    norm = config["shape_slat_normalization"]
    return (
        latent * torch.tensor(norm["std"], device="cuda")[None]
        + torch.tensor(norm["mean"], device="cuda")[None]
    )


@torch.inference_mode()
def generate(engine, job):
    sys.path.insert(0, str(engine / "upstream"))
    from pixal3d.modules.sparse.conv import conv

    conv._backends["none"] = portable
    torch.set_num_threads(4)
    torch.manual_seed(job["seed"])
    weights = engine / "weights"
    config = json.loads((weights / "pipeline_mv.json").read_text())["args"]
    checks = {}
    volume = sample(engine, config, job, checks=checks)
    release()
    decoder = component(weights, config, "sparse_structure_decoder")
    mask = decoder.cuda()(volume) > 0
    coords = torch.argwhere(F.max_pool3d(mask.float(), 2, 2) > 0.5)[
        :, [0, 2, 3, 4]
    ].int()
    del decoder, volume, mask
    release()
    torch.manual_seed(job["seed"])
    latent = sample(engine, config, job, coords)
    release()
    torch.manual_seed(job["seed"])
    decoder = component(weights, config, "shape_slat_decoder")
    if job["resolution"] == 1024:
        progress("Refining surface at 1024")
        high = decoder.cuda().upsample(latent, upsample_times=4)
        decoder.cpu()
        coords = torch.cat(
            [high[:, :1], ((high[:, 1:] + 0.5) / 512 * 63).round().int()], 1
        ).unique(dim=0)
        del high, latent
        release()
        latent = sample(engine, config, job, coords, 1024)
        release()
    progress("Recovering surface")
    h = decoder.cuda()(latent)
    xyz = h.coords[:, 1:].cpu().numpy()
    values = h.feats.float().cpu().numpy()
    del h, latent, decoder
    release()
    progress("Assembling triangles in RAM")
    mesh = surface(xyz, values, job["resolution"])
    mesh.export("raw.glb")
    before = geometry(mesh)
    del mesh
    progress("Closing gaps and smoothing")
    mesh = recover(xyz, values, job["resolution"], sharp=job.get("sharp", False))
    steps = (sampling(config["sparse_structure_sampler"], job, False)["steps"],
             sampling(config["shape_slat_sampler"], job, True)["steps"])
    report(job, steps, before, mesh, checks)
    mesh.export("model.glb")
    progress("Rendering preview")
    preview(mesh)


if __name__ == "__main__":
    try:
        if not torch.cuda.is_available():
            raise RuntimeError("Pixal3D requires a CUDA GPU")
        generate(Path(sys.argv[1]), json.loads(Path("request.json").read_text()))
    except Exception as exc:
        message = str(exc)
        if isinstance(exc, torch.cuda.OutOfMemoryError):
            message = "Out of VRAM. Free GPU memory or choose 512."
        Path("error.txt").write_text(message or type(exc).__name__)
        raise
