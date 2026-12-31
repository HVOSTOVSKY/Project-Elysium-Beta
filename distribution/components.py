"""Resolve optional studios and prepare their required local engines."""

import os
import shutil
import stat
import sys
from pathlib import Path
from urllib.parse import urlsplit

from .acquire import (
    EXE,
    FILES,
    PY,
    ace_archive,
    ace_binary,
    acquire,
    build,
    checked,
    checkout,
    environment,
    verify,
)

NODES = (
    "custom_nodes/ComfyUI-GGUF/nodes.py",
    "custom_nodes/ddrk-omega-sampler/ddrk_omega/sampler.py",
)
OLD_H3 = "diffusion_models/minimax_h3_fl2va_hyperflow_flash_14b-Q4_K_S.gguf"
NEW_H3 = next(iter(FILES["h3"]))
UV = "uv" + EXE
_PYTHONS = (PY,) if EXE else (PY, "bin/python3")
_COMFY_DIRS = ("", "ComfyUI", "comfy/ComfyUI", "engines/ComfyUI")


def _file_size(path):
    """Probe optional libraries once. Integrity checks on selected files still raise."""
    try:
        info = path.stat()
    except OSError:
        return None
    return info.st_size if stat.S_ISREG(info.st_mode) else None


def _candidates(roots, names, required):
    for root in roots:
        for name in names:
            folder = root / name
            if all(_file_size(folder / part) for part in required):
                try:
                    yield folder.resolve(strict=True)
                except (OSError, RuntimeError):
                    # An unmounted drive or symlink loop can hide this candidate.
                    continue


def find(roots, names, required):
    return next(_candidates(roots, names, required), None)


def _runtime(roots, names, programs, required=()):
    """Respect search-root order and keep interpreter symlinks inside their venv."""
    for folder in _candidates(roots, names, required):
        for relative in programs:
            program = folder / relative
            if executable(program):
                return folder, program
    return None


def executable(path):
    return bool(_file_size(path)) and os.access(path, os.X_OK)


def configure(a):
    extra = {"qwen": "imagegen", "ace": "music", "h3": "video", "trellis": "mesh3d"}
    for name in a.features:
        if name not in extra:
            raise ValueError("--features ace,qwen,h3,trellis")
        if extra[name] not in a.modules:
            a.modules.append(extra[name])
    if "imagine" in a.modules and not a.external_comfy:
        a.modules = ["imagegen" if n == "imagine" else n for n in a.modules]
    if a.external_comfy and "imagegen" in a.modules:
        raise ValueError("Use local ComfyUI for imagegen")
    if a.basic_tts and a.tts_model:
        raise ValueError("Select one TTS engine")


class Plan:
    def __init__(self, a, names):
        self.store = (
            (a.component_dir or a.home.with_name(a.home.name + "-engines"))
            .expanduser()
            .resolve()
        )
        if self.store.is_relative_to(a.home.resolve()):
            raise ValueError("Keep engine storage outside the new profile")
        home = Path.home()
        self.roots = list(
            dict.fromkeys(
                [
                    *(p.expanduser().resolve() for p in a.search_root),
                    self.store,
                    home,
                    home / "engines",
                    home / ".local/share",
                    home / "Documents",
                    home / "AI",
                ]
            )
        )
        self.jobs = []
        self.runtime_checks = set()
        self.tools = set()
        self.sections = {}
        self.downloads = []
        self.bytes = 0
        self.locale = a.locale
        self.advanced = "tts" in names and not a.basic_tts and not a.tts_model
        if self.advanced:
            self.speech()
        if "imagegen" in names or "comfyui" in names:
            self.images(a, managed="imagegen" in names)
        if "ace" in a.features and "music" in names:
            self.music()
        if "h3" in a.features and "video" in names:
            self.video()
        if "mesh3d" in names:
            from . import mesh

            mesh.configure(self, a)

    @staticmethod
    def available(tool):
        if tool == "c++":
            return any(shutil.which(k) for k in ("c++", "g++", "clang++", "cl"))
        return bool(shutil.which(tool))

    def job(self, name, fn, tools=()):
        self.jobs.append((name, fn))
        self.tools.update(t for t in tools if not self.available(t))

    def weights(self, group, target):
        for key, record in FILES[group].items():
            path = target / key
            if not path.is_file():
                self.bytes += record[2]
            self.downloads.append((path, record))

    def model_root(self, group):
        roots = (parent / name for parent in self.roots for name in _COMFY_DIRS)
        for root in roots:
            for directory in (root, root / "models"):
                if group == "h3" and find(
                    [directory], [""], [OLD_H3, *list(FILES[group])[1:]]
                ):
                    return directory, OLD_H3
                if all(
                    _file_size(directory / key) == item[2]
                    for key, item in FILES[group].items()
                ):
                    for key, record in FILES[group].items():
                        verify(directory / key, record)
                    return directory, next(iter(FILES[group]))
        folder = self.store / "models"
        self.weights(group, folder)
        return folder, next(iter(FILES[group]))

    def images(self, a, *, managed=False):
        url = urlsplit(a.comfyui)
        if (
            url.hostname not in {"localhost", "127.0.0.1"}
            or url.scheme != "http"
            or not url.port
            or url.path.strip("/")
            or url.username
            or url.query
            or url.fragment
        ):
            raise ValueError("Local ComfyUI · http://127.0.0.1:8188")
        # Within one installation, match Imagine's worker interpreter order.
        interpreters = [f"{env}/{py}" for py in _PYTHONS for env in ("venv", ".venv")]
        found = _runtime(self.roots, _COMFY_DIRS, interpreters, ["main.py", *NODES])
        if found:
            root, python = found
        else:
            root = self.store / "ComfyUI"
            python = root / "venv" / PY

            def install():
                checkout("comfy", root)
                for key, directory in [
                    ("gguf", "ComfyUI-GGUF"),
                    ("ddrk", "ddrk-omega-sampler"),
                ]:
                    checkout(key, root / "custom_nodes" / directory)
                py = environment(
                    root / "venv",
                    [
                        root / "requirements.txt",
                        root / "custom_nodes/ComfyUI-GGUF/requirements.txt",
                    ],
                    "3.12",
                )
                checked(py, "-c", "import torch, gguf, safetensors")
                (root / "models").mkdir(exist_ok=True)

            self.job("ComfyUI + DDRK Omega + GGUF", install, ["git", "uv"])
        folders = [str(root / "models")]
        for existing in _candidates(self.roots, _COMFY_DIRS, ["main.py"]):
            if (existing / "models").is_dir():
                folders.append(str(existing / "models"))
        if "qwen" in a.features:
            folder, _ = self.model_root("qwen")
            folders.insert(0, str(folder))
        self.sections["comfyui"] = {
            "url": a.comfyui,
            "workdir": str(root),
            "output_dir": str(root / "output"),
            "argv": [
                str(python),
                str(root / "main.py"),
                "--listen",
                "127.0.0.1",
                "--port",
                str(url.port),
            ],
            "checkpoint": a.checkpoint,
        }
        self.sections["imagegen"] = {
            "comfy_root": str(root),
            "roots": list(dict.fromkeys(folders)),
        }

        if managed:
            self.sections["imagegen"]["backend"] = "imagine"
            if a.checkpoint:
                from ely.core.image_checkpoint import local_checkpoint
                from ely.i18n import tr

                try:
                    path, _, _ = local_checkpoint(folders, a.checkpoint)
                except (OSError, RuntimeError, ValueError) as error:
                    raise ValueError(tr(a.locale, "setup.checkpoint_error")) from error
                self.sections["imagegen"]["checkpoint"] = str(path)

    def speech(self):
        zonos = _runtime(
            self.roots,
            ["", "zonos3/servers/ggml", "engines/zonos3/servers/ggml", "servers/ggml"],
            ["build/zonos3-server" + EXE],
            list(FILES["zonos"])[:4],
        )
        if zonos:
            z, _ = zonos
        else:
            z = self.store / "zonos3/servers/ggml"

            def install():
                checkout("zonos", self.store / "zonos3")
                binary = build(z, "zonos3-server")
                dest = z / ("build/zonos3-server" + EXE)
                if binary != dest:
                    shutil.copy2(binary, dest)

            self.job("ZONOS3 Mini", install, ["git", "cmake", "c++"])
            self.weights("zonos", z)
        c = find(
            self.roots,
            ["", "CosyVoice", "engines/CosyVoice"],
            [
                "cosyvoice/cli/cosyvoice.py",
                "third_party/Matcha-TTS/matcha/models/components/flow_matching.py",
            ],
        )
        voice_runtime = _runtime(
            self.roots,
            ["venvs/cosyvoice", "CosyVoice/venv", "CosyVoice/.venv"],
            _PYTHONS,
        )
        if c and voice_runtime:
            _, cosy_python = voice_runtime
        else:
            c = self.store / "CosyVoice"
            py = self.store / "venvs/cosyvoice"
            cosy_python = py / PY

            def cosy():
                checkout("cosy", c)
                runtime = environment(py, [c / "requirements.txt"], "3.10")
                checked(
                    runtime, "-c", "import torch, torchaudio, onnxruntime, hyperpyyaml"
                )

            self.job("CosyVoice3", cosy, ["git", "uv"])
        model = find(
            self.roots,
            [
                "",
                "models/tts/Fun-CosyVoice3-0.5B",
                "CosyVoice/pretrained_models/Fun-CosyVoice3-0.5B",
                "Fun-CosyVoice3-0.5B-2512",
            ],
            [name for name in FILES["cosy"] if name != "config.json"],
        )
        if not model:
            model = self.store / "models/tts/Fun-CosyVoice3-0.5B"
            self.weights("cosy", model)
        self.sections["tts"] = {
            "engine": "zonos",
            "zonos_root": str(z),
            "cosy_root": str(c),
            "cosy_model": str(model),
            "cosy_python": str(cosy_python),
        }

    def music(self):
        name = "acemusic" + EXE
        local = _runtime(self.roots, ["", "bin", ".local/bin", "ace"], [name])
        found = (
            local[1] if local else Path(shutil.which(name) or self.store / "ace" / name)
        )

        def install():
            binary = found if executable(found) else ace_binary(self.store / "ace")
            checked(binary, "setup", "--model", "flash")
            checked(binary, "download", "--model", "flash")

        if not executable(found):
            found = self.store / "ace" / name
            self.bytes += FILES["ace"][ace_archive()][2]
        self.job("ACE-Music V1 Flash · setup + download", install, ["uv"])
        self.sections["music"] = {"ace_binary": str(found)}

    def video(self):
        name = "sd-cli" + EXE
        local = _runtime(
            self.roots, ["", "sd-h3", "engines/sd-h3", "sd-h3/build/bin", "bin"], [name]
        )
        binary = (
            local[1]
            if local
            else Path(shutil.which(name) or self.store / "sd-h3" / name)
        )
        if not executable(binary):
            root = self.store / "sd-h3"
            binary = root / name

            def install():
                checkout("sd", root)
                shutil.copy2(build(root, "sd-cli"), binary)

            self.job("MiniMax H3 Flash · sd-cli", install, ["git", "cmake", "c++"])
        models, diffusion = self.model_root("h3")
        self.sections["video"] = {
            "h3_binary": str(binary),
            "h3_models": str(models),
            "h3_diffusion": diffusion,
        }

    def describe(self):
        for name, section in self.sections.items():
            print(
                {
                    "tts": "ZONOS3 Mini + CosyVoice3",
                    "imagegen": "Imagine · DDRK Omega",
                    "music": "ACE-Music V1 Flash",
                    "video": "MiniMax H3 Flash",
                    "mesh3d": "3D · Pixal3D MV · Linux / NVIDIA CUDA",
                    "comfyui": "ComfyUI",
                }[name]
            )
            for key, value in section.items():
                if value and key != "argv":
                    print("   ", key, "·", value)
        for name, _ in self.jobs:
            print(" +", name)
        if self.downloads or self.jobs:
            print(
                " ↓", self.store, f"· ≥ {self.bytes / 1e9:.2f} GB", *sorted(self.tools)
            )

    def run(self):
        if self.runtime_checks:
            from .mesh import check_runtime

            for runtime in sorted(self.runtime_checks):
                check_runtime(runtime)
        if not self.jobs and not self.downloads:
            return
        self.store.mkdir(mode=0o700, parents=True, exist_ok=True)
        if shutil.disk_usage(self.store).free < self.bytes:
            raise ValueError(f"Free space < {self.bytes / 1e9:.2f} GB")
        if "uv" in self.tools:
            folder = self.store / "tools"
            checked(sys.executable, "-m", "pip", "install", "--target", folder, "uv")
            os.environ["PATH"] = (
                str(folder / ("Scripts" if EXE else "bin"))
                + os.pathsep
                + os.environ["PATH"]
            )
        unavailable = [tool for tool in self.tools if not self.available(tool)]
        if unavailable:
            raise ValueError("Missing tools · " + ", ".join(sorted(unavailable)))
        for name, action in self.jobs:
            print(" →", name, flush=True)
            action()
        for path, record in self.downloads:
            acquire(path, record)
