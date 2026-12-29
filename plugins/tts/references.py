"""Prefer personal references, then the studio voice bundled with the speech module."""

import hashlib
from pathlib import Path

BUNDLED = Path(__file__).with_name("voices")
DEMO = {
    "zonos/eliza.embedding.npy": (
        896,
        "daf3e82d2e6f2ce2fe90c73473a312a721295ae7f85763f99c87ee2f861063a9",
    ),
    "zonos/eliza.codes.npy": (
        9168,
        "4b8c8288b45e1a3ff5aa3adc05a4af386f5889e9ab47902ff36f9daa8900ded2",
    ),
    "asset/zero_shot_prompt.wav": (
        334138,
        "c7b31d6dbe7cc6a716dded00550db5b50940bf209e424e4ad207b12e657c8ff6",
    ),
}


def _demo(root: Path, name: str) -> bool:
    path = root / name
    size, digest = DEMO[name]
    try:
        if not path.is_file() or path.stat().st_size != size:
            return False
        with path.open("rb") as stream:
            return hashlib.sha256(stream.read(size + 1)).hexdigest() == digest
    except OSError:
        return False


def zonos_folder(home: Path, settings: dict) -> Path:
    custom = settings.get("voices")
    folder = Path(custom).expanduser() if custom else home / "models/voices"
    if (folder / "zonos/eliza-studio.embedding.npy").is_file():
        return folder
    if custom or (folder / "zonos/eliza.embedding.npy").is_file():
        if not (
            _demo(folder, "zonos/eliza.embedding.npy")
            and _demo(folder, "zonos/eliza.codes.npy")
        ):
            return folder
    return BUNDLED if BUNDLED.is_dir() else folder


def cosy_reference(
    home: Path, root: Path, settings: dict, prompt: str
) -> tuple[Path, str]:
    if settings.get("cosy_sample"):
        sample = Path(settings["cosy_sample"]).expanduser()
        demo = "asset/zero_shot_prompt.wav"
        if (
            "cosy_prompt" in settings
            or sample != root / demo
            or not BUNDLED.is_dir()
            or not _demo(root, demo)
        ):
            return sample, settings.get("cosy_prompt", "希望你以后能够做的比我还好呦。")
    folder = home / "models/voices/eliza-anime"
    for name in ("anime_5_studio_24k.wav", "anime_5_clean_24k.wav"):
        if (folder / name).is_file():
            return folder / name, prompt
    return BUNDLED / "eliza-anime/anime_5_studio_24k.wav", prompt
