"""Local TRELLIS text pipeline using CLIP, SLat and FlexiCubes."""

import json
import sys
from pathlib import Path

import numpy as np
import torch
import trimesh
from quality import geometry, report, sampling
from safetensors.torch import load_file
from surface import preview
from trellis_ops import configure
from worker import progress, release


def condition(engine, prompt):
    from transformers import CLIPTextModel, CLIPTokenizer

    path = engine / "weights/clip"
    tokenizer = CLIPTokenizer.from_pretrained(path, local_files_only=True)
    tokens = tokenizer(
        [prompt, ""],
        max_length=77,
        padding="max_length",
        truncation=False,
        return_tensors=None,
    )["input_ids"]
    if len(tokens[0]) > 77:
        raise ValueError("Shorten the prompt to 75 CLIP tokens or fewer.")
    encoder = CLIPTextModel.from_pretrained(path, local_files_only=True).eval().cuda()
    text = encoder(input_ids=torch.tensor(tokens, device="cuda")).last_hidden_state
    return {"cond": text[:1], "neg_cond": text[1:]}


def component(engine, config, key):
    from trellis import models

    path = engine / "weights/ckpts" / Path(config["models"][key]).name
    spec = json.loads(path.with_suffix(".json").read_text())
    model = getattr(models, spec["name"])(**spec["args"])
    model.load_state_dict(
        load_file(str(path.with_suffix(".safetensors")), device="cpu")
    )
    return model.eval().cuda()


def sparse_noise(coords, channels, patch_size):
    from trellis.modules.sparse import SparseTensor

    noise = SparseTensor(
        feats=torch.randn(len(coords), channels).to(coords.device), coords=coords
    )
    noise._scale = (patch_size,) * 3
    return noise


def sample(engine, config, cond, coords=None, *, job=None):
    from trellis.pipelines.samplers import FlowEulerGuidanceIntervalSampler

    stage = "sparse_structure" if coords is None else "slat"
    model = component(engine, config, stage + "_flow_model")
    if coords is None:
        noise = torch.randn(1, model.in_channels, *([model.resolution] * 3)).cuda()
    else:
        noise = sparse_noise(coords, model.in_channels, model.patch_size)
    spec = config[stage + "_sampler"]
    params = sampling(spec, job or {}, coords is not None)
    sampler = FlowEulerGuidanceIntervalSampler(**spec["args"])
    result = sampler.sample(model, noise, **cond, **params, verbose=True).samples
    if not torch.isfinite(result if coords is None else result.feats).all():
        raise ValueError(f"Numerical failure in TRELLIS at {stage}")
    return result


def remove_dust(mesh):
    """Remove small disconnected fragments without discarding the primary object."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    faces = mesh.faces
    graph = coo_matrix(
        (
            np.ones(len(faces) * 2, np.uint8),
            (faces[:, :2].ravel(), faces[:, 1:].ravel()),
        ),
        shape=(len(mesh.vertices),) * 2,
    )
    _, labels = connected_components(graph, directed=False)
    group = labels[faces[:, 0]]
    count = np.bincount(group)
    keep = count[group] >= min(201, max(1, int(count.max()) // 50))
    mesh.update_faces(keep)
    mesh.remove_unreferenced_vertices()


def finish(mesh, *, sharp=False):
    remove_dust(mesh)
    if sharp:
        trimesh.smoothing.filter_taubin(mesh, lamb=0.32, nu=0.33, iterations=2)
    else:
        trimesh.smoothing.filter_taubin(mesh, lamb=0.44, nu=0.45, iterations=6)


@torch.inference_mode()
def generate(engine, job):
    configure(engine)
    torch.set_num_threads(4)
    config = json.loads((engine / "weights/pipeline.json").read_text())["args"]
    progress("Encoding text")
    cond = condition(engine, job["prompt"])
    release()
    progress("Building volume")
    torch.manual_seed(job["seed"])
    volume = sample(engine, config, cond, job=job)
    release()
    decoder = component(engine, config, "sparse_structure_decoder")
    coords = torch.argwhere(decoder(volume) > 0)[:, [0, 2, 3, 4]].int()
    del volume, decoder
    if not len(coords):
        raise ValueError("Empty volume. Refine the description or try another seed.")
    release()
    progress(f"Refining shape · {len(coords)}")
    latent = sample(engine, config, cond, coords, job=job)
    norm = config["slat_normalization"]
    latent = (
        latent * torch.tensor(norm["std"], device="cuda")[None]
        + torch.tensor(norm["mean"], device="cuda")[None]
    )
    del cond
    release()
    progress("Recovering surface")
    decoder = component(engine, config, "slat_decoder_mesh")
    result = decoder(latent)[0]
    if not result.success or not torch.isfinite(result.vertices).all():
        raise ValueError("TRELLIS could not build a surface")
    vertices = result.vertices.cpu().numpy()[:, [0, 2, 1]] * np.array([1.0, 1.0, -1.0])
    mesh = trimesh.Trimesh(vertices, result.faces.cpu().numpy(), process=False)
    del result, latent, decoder
    release()
    mesh.export("raw.glb")
    before = geometry(mesh)
    finish(mesh, sharp=job.get("sharp", False))
    steps = (sampling(config["sparse_structure_sampler"], job, False)["steps"],
             sampling(config["slat_sampler"], job, True)["steps"])
    report(job, steps, before, mesh)
    if not np.isfinite(mesh.vertices).all():
        raise ValueError("Non-finite vertices after TRELLIS smoothing")
    mesh.export("model.glb")
    progress("Rendering preview")
    preview(mesh)


if __name__ == "__main__":
    try:
        if not torch.cuda.is_available():
            raise RuntimeError("TRELLIS requires a CUDA GPU")
        generate(Path(sys.argv[1]), json.loads(Path("request.json").read_text()))
    except Exception as exc:
        message = str(exc)
        if isinstance(exc, torch.cuda.OutOfMemoryError):
            message = "Out of VRAM. Free GPU memory before retrying TRELLIS."
        Path("error.txt").write_text(message or type(exc).__name__)
        raise
