"""Add VRM 0.x visemes using existing facial morphs."""

from __future__ import annotations

import argparse
import json
import struct
from pathlib import Path

VISEMES = {
    "v_close": "Fcl_MTH_Close",
    "v_small": "Fcl_MTH_Small",
}


def _target(doc: dict, wanted: str) -> tuple[int, int]:
    for mesh_index, mesh in enumerate(doc.get("meshes", [])):
        primitives = mesh.get("primitives", [])
        names = (
            mesh.get("extras", {}).get("targetNames")
            or (
                primitives[0].get("extras", {}).get("targetNames") if primitives else []
            )
            or []
        )
        if wanted not in names:
            continue
        if any(
            len(primitive.get("targets", [])) != len(names) for primitive in primitives
        ):
            raise ValueError(f"у {wanted} разная длина морфов в примитивах")
        return mesh_index, names.index(wanted)
    raise ValueError(f"в модели нет морфа {wanted}")


def add_viseme_groups(doc: dict) -> list[str]:
    """Bind visemes to available morph targets and return the new bindings."""
    master = doc["extensions"]["VRM"]["blendShapeMaster"]
    groups = master.setdefault("blendShapeGroups", [])
    added = []
    for name, target in VISEMES.items():
        bind = {
            "mesh": _target(doc, target)[0],
            "index": _target(doc, target)[1],
            "weight": 100,
        }
        if any(
            group.get("name") == name and group.get("binds") != [bind]
            for group in groups
        ):
            raise ValueError(f"группа {name} уже привязана к другому морфу")
        if any(group.get("name") == name for group in groups):
            continue
        groups.append(
            {
                "name": name,
                "presetName": "unknown",
                "binds": [bind],
                "materialValues": [],
            }
        )
        added.append(name)
    return added


def patch_glb(data: bytes) -> tuple[bytes, list[str]]:
    magic, version, _total = struct.unpack_from("<4sII", data, 0)
    if magic != b"glTF" or version != 2:
        raise ValueError("нужен glb/VRM 2.0")
    chunks = []
    doc = None
    at = 12
    while at < len(data):
        size, kind = struct.unpack_from("<I4s", data, at)
        body = data[at + 8 : at + 8 + size]
        if len(body) != size:
            raise ValueError("оборванный glTF-чанк")
        if kind == b"JSON":
            doc = json.loads(body.decode("utf-8"))
        chunks.append((kind, body))
        at += 8 + size
    if doc is None:
        raise ValueError("в файле нет JSON-части")
    added = add_viseme_groups(doc)
    raw_json = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode()
    raw_json += b" " * (-len(raw_json) % 4)
    out = bytearray(struct.pack("<4sII", b"glTF", 2, 0))
    for kind, body in chunks:
        if kind == b"JSON":
            body = raw_json
        out += struct.pack("<I4s", len(body), kind) + body
    struct.pack_into("<I", out, 8, len(out))
    return bytes(out), added


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.input.resolve() == args.output.resolve():
        parser.error("исходник не перезаписываем: укажи другой output")
    patched, added = patch_glb(args.input.read_bytes())
    if args.output.exists():
        parser.error(f"не перезаписываю {args.output}")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("xb") as output:
        output.write(patched)
    print(f"{args.output}: добавлены {', '.join(added) or 'нет новых групп'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
