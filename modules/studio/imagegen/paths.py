"""Share paths across Imagine and comparison tools."""

import os
import shlex
from pathlib import Path

from ely.paths import profile_home

ModelRoots = str | Path | list[str] | tuple[Path, ...]


def model_roots(section: dict) -> list[str]:
    roots = section.get("roots")
    if isinstance(roots, (str, Path)):
        roots = [roots]
    if not isinstance(roots, (list, tuple)):
        return []
    return [str(Path(root).expanduser()) for root in roots
            if isinstance(root, (str, Path)) and str(root).strip()]


def library_paths(roots: ModelRoots) -> tuple[Path, ...]:
    """Freeze relative paths before changing the worker's directory."""
    paths = model_roots({"roots": roots})
    return tuple(dict.fromkeys(Path(item).absolute() for item in paths))


def file_present(path: str | Path) -> bool:
    """Treat an inaccessible library as offline, including on Python 3.11."""
    try:
        return Path(path).is_file()
    except OSError:
        return False


def find_weight(roots: ModelRoots, kind: str, needle: str, *, prefix_only: bool = False) -> str:
    """Prefer an exact name, then library order, then the shallowest match."""
    key = needle.strip().casefold()
    if not key or "/" in key or "\\" in key:
        return ""
    folders = (kind, "clip") if kind == "text_encoders" else (kind,)

    # This legacy VAE spelling is distinct from the versioned Qwen 2.1 weights.
    exact = {key}
    if kind == "vae" and key == "qwenimagevae":
        exact.add("qwen_image_vae")

    def matches():
        for index, root in enumerate(library_paths(roots)):
            for alias, folder in enumerate(folders):
                base = root / folder
                for parent, _, files in os.walk(base, followlinks=False):
                    for name in files:
                        if not name.casefold().endswith((".safetensors", ".sft")):
                            continue
                        path = Path(parent) / name
                        stem = path.stem.casefold()
                        if name.casefold() in exact or stem in exact:
                            rank = 0
                        elif stem.startswith(key):
                            rank = 1
                        elif not prefix_only and key in stem:
                            rank = 2
                        else:
                            continue
                        if file_present(path):
                            rel = path.relative_to(base)
                            yield (rank, index, alias, len(rel.parts),
                                   path.suffix.lower() == ".sft", str(rel).casefold(), str(path))

    match = min(matches(), default=None)
    return match[-1] if match else ""


def comfy_directory(section: dict, comfyui: dict | None = None, *,
                    home: str | Path | None = None) -> str:
    """Use explicit engine paths only. Model directories may contain untrusted files."""
    workdir = comfyui.get("workdir") if isinstance(comfyui, dict) else None
    for value in (section.get("comfy_root"), workdir):
        if isinstance(value, (str, Path)) and str(value).strip():
            return str(Path(value).expanduser())
    base = Path(home).expanduser() if home else profile_home()
    return str(base / "engines" / "ComfyUI")


def cpu_requested(comfyui: dict | None, root: str) -> bool:
    """Read the device flag of this ComfyUI installation without running its launcher."""
    if not isinstance(comfyui, dict):
        return False
    args = comfyui.get("argv") or comfyui.get("command")
    if isinstance(args, str):
        if os.name != "posix" or any(char in args for char in "|;&<>$\x60*?~\n"):
            return False
        try:
            args = shlex.split(args, comments=True)
        except ValueError:
            return False
        if args[:1] == ["exec"]:
            args = args[1:]
    if not isinstance(args, list) or not all(isinstance(s, str) and "\0" not in s for s in args):
        return False
    if "--cpu" not in args or not args[0] or "=" in args[0]:
        return False
    # Restrict the match to script arguments, not interpreter flags or another command.
    index = 0 if Path(args[0]).name == "main.py" else 1
    while index < len(args) and args[index] in ("-u", "-s", "-B", "-I", "-E", "-O"):
        index += 1
    if index >= len(args) or Path(args[index]).name != "main.py":
        return False
    options = args[index + 1:]
    if "--" in options:
        options = options[:options.index("--")]
    if "--cpu" not in options:
        return False
    try:
        selected = Path(root).expanduser().resolve()
        workdir = Path(comfyui.get("workdir") or selected).expanduser().resolve()
        script = Path(args[index]).expanduser()
        return workdir == selected and (workdir / script).resolve() == (selected / "main.py").resolve()
    except (OSError, RuntimeError, TypeError, ValueError):
        return False
