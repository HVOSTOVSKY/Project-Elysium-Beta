"""Add fine strands to VRM hair color and normal maps."""

from __future__ import annotations

import argparse
import io
import sys
from pathlib import Path

import numpy as np
from PIL import Image

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools.eliza_vrm import split, write_glb


def detailed_texture(image: Image.Image, kind: str, scale: int) -> Image.Image:
    """Generate matching strands in color or tangent-space normals."""
    if scale < 1 or scale > 4:
        raise ValueError("scale должен быть от 1 до 4")
    enlarged = image.convert("RGBA").resize(
        (image.width * scale, image.height * scale), Image.Resampling.LANCZOS
    )
    rgba = np.asarray(enlarged).astype(np.float32)
    y, x = np.mgrid[0 : enlarged.height, 0 : enlarged.width].astype(np.float32)
    x /= max(1, enlarged.width - 1)
    y /= max(1, enlarged.height - 1)
    phase = x * (2 * np.pi * 72) + 0.6 * np.sin(y * (2 * np.pi * 2)) + 0.35
    wave = np.sin(phase)
    fine = np.sin(x * (2 * np.pi * 181) + 0.4 * np.sin(y * (2 * np.pi * 4)) + 0.2)
    if kind == "base":
        factor = 1.0 + 0.045 * wave + 0.018 * fine
        rgba[..., :3] = np.clip(rgba[..., :3] * factor[..., None], 0, 255)
    elif kind == "normal":
        normal = rgba[..., :3] / 127.5 - 1.0
        normal[..., 0] += 0.08 * wave + 0.025 * fine
        normal[..., 1] += 0.012 * np.sin(y * (2 * np.pi * 5) + phase * 0.08)
        length = np.maximum(np.linalg.norm(normal, axis=-1, keepdims=True), 1e-6)
        rgba[..., :3] = np.clip((normal / length + 1.0) * 127.5, 0, 255)
    else:
        raise ValueError(f"неизвестный тип текстуры: {kind}")
    return Image.fromarray(rgba.astype(np.uint8), "RGBA")


def encoded(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.save(out, "PNG", optimize=True)
    return out.getvalue()


def upgrade_hair(data: bytes, scale: int = 2) -> tuple[bytes, dict]:
    """Update only the three hair maps while preserving other buffer views."""
    doc, views = split(data)
    material = next(
        (
            item
            for item in doc.get("materials", [])
            if "Hair_00_HAIR" in item.get("name", "")
        ),
        None,
    )
    if material is None:
        raise ValueError("в модели нет материала Hair_00_HAIR")
    pbr = material.get("pbrMetallicRoughness", {})
    wanted = (
        ("base", pbr.get("baseColorTexture", {}).get("index")),
        ("normal", material.get("normalTexture", {}).get("index")),
        ("emission", material.get("emissiveTexture", {}).get("index")),
    )
    stats = {"scale": scale, "textures": {}}
    for kind, texture in wanted:
        if texture is None:
            continue
        source = doc["textures"][texture]["source"]
        image_info = doc["images"][source]
        view = image_info["bufferView"]
        image = Image.open(io.BytesIO(views[view]))
        if kind == "emission":
            upgraded = image.convert("RGBA").resize(
                (image.width * scale, image.height * scale), Image.Resampling.LANCZOS
            )
        else:
            upgraded = detailed_texture(image, kind, scale)
        views[view] = encoded(upgraded)
        image_info["mimeType"] = "image/png"
        stats["textures"][kind] = {
            "size": list(upgraded.size),
            "bytes": len(views[view]),
        }
    return write_glb(doc, views), stats


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--scale", type=int, default=2)
    args = parser.parse_args()
    if args.input.resolve() == args.output.resolve():
        parser.error("исходник не перезаписываем: укажи другой output")
    if args.output.exists():
        parser.error(f"не перезаписываю {args.output}")
    patched, stats = upgrade_hair(args.input.read_bytes(), args.scale)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("xb") as output:
        output.write(patched)
    print(f"{args.output}: {stats}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
