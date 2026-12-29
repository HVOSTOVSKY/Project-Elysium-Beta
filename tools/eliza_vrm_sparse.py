"""Compress dense VRM morph targets into sparse glTF accessors."""

from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools.eliza_vrm import split, write_glb


def references(obj):
    if isinstance(obj, dict):
        if "bufferView" in obj:
            yield obj
        for value in obj.values():
            yield from references(value)
    elif isinstance(obj, list):
        for item in obj:
            yield from references(item)


def deltas(accessor, view, source):
    stride = view.get("byteStride", 12)
    count = accessor["count"]
    start = accessor.get("byteOffset", 0)
    if (
        count < 1
        or start < 0
        or stride < 12
        or stride % 4
        or start + (count - 1) * stride + 12 > len(source)
    ):
        raise ValueError("Некорректные границы морфа")
    indices = bytearray()
    values = bytearray()
    fmt = "<H" if count <= 65535 else "<I"
    for i in range(count):
        offset = start + i * stride
        if any(struct.unpack_from("<3f", source, offset)):
            indices.extend(struct.pack(fmt, i))
            values.extend(source[offset : offset + 12])
    return bytes(indices), bytes(values)


def sparsify(doc: dict, views: list[bytes]) -> dict[str, int]:
    """Convert dense POSITION and NORMAL morph deltas to sparse accessors."""
    targets = {
        target[attr]
        for mesh in doc.get("meshes", [])
        for primitive in mesh["primitives"]
        for target in primitive.get("targets", [])
        for attr in ("POSITION", "NORMAL")
        if attr in target
    }
    accessors = doc.get("accessors", [])
    stats = {"accessors": 0, "dense": 0, "nonzero": 0}
    metadata = doc["bufferViews"]
    prepared = {}
    for index in sorted(targets):
        if not 0 <= index < len(accessors):
            raise ValueError("Нет атрибута морфа")
        acc = accessors[index]
        if (
            "sparse" in acc
            or acc.get("componentType") != 5126
            or acc.get("type") != "VEC3"
            or "bufferView" not in acc
        ):
            continue
        src = acc["bufferView"]
        if not 0 <= src < len(views):
            raise ValueError("Нет буфера морфа")
        indices, values = deltas(acc, metadata[src], views[src])
        if indices:
            prepared[index] = (indices, values)
    if not prepared:
        return stats
    removed = {accessors[i].pop("bufferView") for i in prepared}
    refs = list(references(doc))
    removed.difference_update(ref["bufferView"] for ref in refs)
    mapping = {
        old: new
        for new, old in enumerate(i for i in range(len(views)) if i not in removed)
    }
    for ref in refs:
        ref["bufferView"] = mapping[ref["bufferView"]]
    metadata[:] = [metadata[i] for i in mapping]
    views[:] = [views[i] for i in mapping]

    def append(data):
        metadata.append({"buffer": 0, "byteLength": len(data)})
        views.append(data)
        return len(views) - 1

    zeros = {}
    for index, (indices, values) in prepared.items():
        acc = accessors[index]
        count = acc["count"]
        if count not in zeros:
            zeros[count] = append(bytes(count * 12))
        acc["bufferView"] = zeros[count]
        acc["byteOffset"] = 0
        nonzero = len(values) // 12
        acc["sparse"] = {
            "count": nonzero,
            "indices": {
                "bufferView": append(indices),
                "componentType": 5123 if count <= 65535 else 5125,
            },
            "values": {"bufferView": append(values)},
        }
        stats["accessors"] += 1
        stats["dense"] += count
        stats["nonzero"] += nonzero
    return stats


def sparse_glb(data: bytes) -> tuple[bytes, dict[str, int]]:
    doc, views = split(data)
    stats = sparsify(doc, views)
    return (write_glb(doc, views) if stats["accessors"] else data), stats


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.input.resolve() == args.output.resolve():
        parser.error("исходник не перезаписываем: укажи другой output")
    if args.output.exists():
        parser.error(f"не перезаписываю {args.output}")
    patched, stats = sparse_glb(args.input.read_bytes())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("xb") as output:
        output.write(patched)
    print(
        f"{args.output}: {stats['accessors']} разреженных аксессоров, "
        f"{stats['nonzero']} из {stats['dense']} вершин"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
