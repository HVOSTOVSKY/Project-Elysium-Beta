"""Read and assemble self-contained GLB and VRM files with aligned buffers."""

import json
import struct


def read_glb(data: bytes) -> tuple[dict, bytes]:
    if len(data) < 12 or struct.unpack_from("<4sII", data) != (b"glTF", 2, len(data)):
        raise ValueError("Неверный заголовок или длина GLB")
    at = 12
    chunks = {}
    while at < len(data):
        if at + 8 > len(data):
            raise ValueError("Оборванный заголовок блока GLB")
        size, kind = struct.unpack_from("<I4s", data, at)
        at += 8
        if size % 4 or at + size > len(data) or kind in chunks:
            raise ValueError("Неверный размер или повтор блока GLB")
        if kind not in (b"JSON", b"BIN\x00"):
            raise ValueError("Неизвестный блок нельзя сохранить при переупаковке")
        chunks[kind] = data[at : at + size]
        at += size
    if next(iter(chunks), None) != b"JSON":
        raise ValueError("GLB должен начинаться с JSON")
    js = json.loads(chunks[b"JSON"])
    binary = chunks.get(b"BIN\x00", b"")
    buffers = js.get("buffers", [])
    if len(buffers) > 1 or (buffers and "uri" in buffers[0]):
        raise ValueError("Нужен автономный GLB с одним встроенным буфером")
    if buffers and not 0 <= len(binary) - buffers[0]["byteLength"] <= 3:
        raise ValueError("Размер буфера не соответствует BIN")
    return js, binary


def write_glb(js: dict, views: list[bytes]) -> bytes:
    """Repack contiguous buffer views on four-byte boundaries."""
    blob = bytearray()
    for view, body in zip(js["bufferViews"], views, strict=True):
        while len(blob) % 4:
            blob.append(0)
        view["byteOffset"] = len(blob)
        view["byteLength"] = len(body)
        view["buffer"] = 0
        blob += body
    while len(blob) % 4:
        blob.append(0)
    js["buffers"] = [{"byteLength": len(blob)}]
    text = json.dumps(js, ensure_ascii=False, separators=(",", ":")).encode()
    text += b" " * ((4 - len(text) % 4) % 4)
    total = 12 + 8 + len(text) + 8 + len(blob)
    return (
        struct.pack("<4sII", b"glTF", 2, total)
        + struct.pack("<I4s", len(text), b"JSON")
        + text
        + struct.pack("<I4s", len(blob), b"BIN\x00")
        + bytes(blob)
    )


def split(data: bytes) -> tuple[dict, list[bytes]]:
    js, binary = read_glb(data)
    limit = js["buffers"][0]["byteLength"] if js.get("buffers") else len(binary)
    views = []
    for view in js["bufferViews"]:
        start, size = view.get("byteOffset", 0), view["byteLength"]
        if view.get("buffer", 0) != 0 or min(start, size) < 0 or start + size > limit:
            raise ValueError("Выход за границы встроенного буфера")
        views.append(binary[start : start + size])
    return js, views
