"""Resolve optional local mesh generators without modifying external environments."""

import os
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from .acquire import FILES, checked, checkout, environment, verify

RUNTIME = (
    "torch>=2.7,<3",
    "torchvision>=0.22,<1",
    "transformers>=5,<6",
    "safetensors>=0.5",
    "numpy>=1.26,<3",
    "scipy>=1.13,<2",
    "scikit-image>=0.24",
    "Pillow>=10",
    "opencv-python-headless>=4.10,<5",
    "einops>=0.8",
    "trimesh>=4.5,<5",
    "easydict>=1.13",
    "tqdm>=4.66",
)
PROBE = """import torch, torchvision, cv2, numpy, scipy, skimage, PIL, einops, trimesh, easydict, safetensors
from transformers import DINOv3ViTModel, CLIPTextModel, CLIPTokenizer
if not torch.cuda.is_available():
    raise SystemExit('No CUDA GPU available. Check the NVIDIA driver.')
"""


def create_runtime(path):
    if path.is_symlink() or (path.exists() and not (path / "pyvenv.cfg").is_file()):
        raise ValueError(f"Expected a private virtual environment at {path}")
    python = environment(path, [], "3.12")
    checked(
        "uv", "pip", "install", "--python", python, "--torch-backend", "cu128", *RUNTIME
    )
    check_runtime(path)


def check_runtime(path):
    checked(path / "bin/python", "-I", "-B", "-c", PROBE)


def link_runtime(folder, runtime):
    folder.mkdir(parents=True, exist_ok=True)
    link = folder / "runtime"
    if not link.exists() and not link.is_symlink():
        link.symlink_to(runtime, target_is_directory=True)
    if link.resolve() != runtime.resolve():
        raise ValueError(f"Refusing to replace {link}")


def sources(key, folder, runtime):
    link_runtime(folder, runtime)
    if key == "pixal3d":
        checkout("pixal3d", folder / "upstream")
        return
    checkout("trellis", folder / "upstream")
    checkout("flexicubes", folder / "flexicubes")
    target = folder / "inference"
    if target.exists():
        if not (
            target / "trellis/representations/mesh/flexicubes/flexicubes.py"
        ).is_file():
            raise ValueError(f"Incomplete inference tree at {target}")
        return
    with TemporaryDirectory(dir=folder) as tmp:
        stage = Path(tmp) / "inference"
        prepare(folder / "upstream", stage, folder / "flexicubes")
        stage.rename(target)


def installed(roots, key):
    entry = (
        ("upstream/pixal3d/__init__.py",)
        if key == "pixal3d"
        else (
            "inference/trellis/models/structured_latent_flow.py",
            "inference/trellis/representations/mesh/flexicubes/flexicubes.py",
        )
    )
    for root in roots:
        for folder in (root / key, root / "engines" / key, root):
            python = folder / "runtime/bin/python"
            if not python.is_file() or not os.access(python, os.X_OK):
                continue
            if all((folder / name).is_file() for name in (*entry, *FILES[key])):
                for name, record in FILES[key].items():
                    verify(folder / name, record)
                return folder.resolve()
    return None


def configure(plan, args):
    if sys.platform != "linux":
        raise ValueError("mesh3d requires Linux and an NVIDIA CUDA GPU")
    roots = [plan.store, *(path.expanduser().resolve() for path in args.search_root)]
    selected = {"pixal3d": "pixal3d"}
    if "trellis" in args.features:
        selected["trellis"] = "trellis-text"
    section = plan.sections["mesh3d"] = {}
    runtime = None
    for engine, key in selected.items():
        existing = installed(roots, key)
        if existing:
            plan.runtime_checks.add((existing / "runtime").resolve())
            section[engine] = str(existing)
            continue
        folder = plan.store / key
        if folder.is_symlink() or folder.resolve() != folder:
            raise ValueError(f"Redirected engine folder {folder}")
        if runtime is None:
            runtime = plan.store / "mesh-runtime"
            plan.job(
                "Linux · NVIDIA CUDA · Python 3.12 · " + " ".join(RUNTIME),
                lambda venv=runtime: create_runtime(venv),
                ("uv",),
            )
        plan.job(
            key + " · Git",
            lambda k=key, p=folder, venv=runtime: sources(k, p, venv),
            ("git",),
        )
        for name in FILES[key]:
            if not (folder / name).resolve().is_relative_to(folder):
                raise ValueError(f"Redirected engine file {name}")
        plan.weights(key, folder)
        section[engine] = str(folder)


def prepare(source, target, flex_source):
    """Apply the sparse CPU-compatible inference changes to a private copy."""
    shutil.copytree(
        source / "trellis",
        target / "trellis",
        ignore=shutil.ignore_patterns("__pycache__", ".git"),
    )
    base = target / "trellis"
    for name, content in {
        "__init__.py": "",
        "pipelines/__init__.py": "from . import samplers",
        "representations/__init__.py": "from .mesh import MeshExtractResult",
        "models/structured_latent_vae/__init__.py": "from .decoder_mesh import SLatMeshDecoder",
    }.items():
        (base / name).write_text(content + "\n")
    for name in ("full_attn", "windowed_attn", "serialized_attn"):
        p = base / "modules/sparse/attention" / (name + ".py")
        s = p.read_text()
        p.write_text(s[: s.index("if ATTN ==")] + s[s.index("__all__") :])
    flex = base / "representations/mesh/flexicubes/flexicubes.py"
    shutil.copytree(
        flex_source,
        flex.parent,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns(".git"),
    )
    s = flex.read_text().replace(
        "from kaolin.utils.testing import check_tensor",
        "from trellis_ops import check_tensor",
    )
    s = s.replace(
        "vol_idx = torch.nonzero(problem_config_full[..., 0] == 0)",
        "vol_idx = self.grid_coords",
    )
    flex.write_text(s)
    path = base / "representations/mesh/cube2mesh.py"
    s = path.read_text()
    a = s.index("        verts, cube = construct_dense_grid")
    b = s.index("        self.use_color", a)
    path.write_text(s[:a] + s[b:])
