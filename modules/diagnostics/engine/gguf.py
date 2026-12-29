"""Read GGUF metadata, tensor names and vocabulary without loading weights."""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO

_SCALARS = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f",
            7: "<?", 10: "<Q", 11: "<q", 12: "<d"}
_STRING, _ARRAY = 8, 9

KEEP_ARRAYS = ("tokenizer.ggml.tokens", "tokenizer.ggml.token_type")
_SHORT = 64

class GGUFError(ValueError):
    pass

@dataclass
class GGUF:
    path: Path
    version: int = 0
    meta: dict[str, Any] = field(default_factory=dict)
    tensors: list[str] = field(default_factory=list)

    @property
    def arch(self) -> str:
        return str(self.meta.get("general.architecture") or "")

    def key(self, name: str, default: Any = None) -> Any:
        """Qualify metadata keys with the model architecture."""
        return self.meta.get(f"{self.arch}.{name}", default)

def _read(f: BinaryIO, fmt: str):
    size = struct.calcsize(fmt)
    data = f.read(size)
    if len(data) != size:
        raise GGUFError("файл оборван посреди заголовка")
    return struct.unpack(fmt, data)[0]

def _string(f: BinaryIO) -> str:
    n = _read(f, "<Q")
    if n > 1 << 24:
        raise GGUFError(f"строка в {n} байт — заголовок испорчен")
    return f.read(n).decode("utf-8", "replace")

def _skip_string(f: BinaryIO) -> None:
    f.seek(_read(f, "<Q"), 1)

def _value(f: BinaryIO, vtype: int, name: str, tokens: bool) -> Any:
    if vtype in _SCALARS:
        return _read(f, _SCALARS[vtype])
    if vtype == _STRING:
        return _string(f)
    if vtype != _ARRAY:
        raise GGUFError(f"неизвестный тип значения {vtype} у «{name}»")
    itype = _read(f, "<I")
    count = _read(f, "<Q")
    keep = count <= _SHORT or (tokens and name in KEEP_ARRAYS)
    if itype in _SCALARS:
        fmt = _SCALARS[itype]
        size = struct.calcsize(fmt)
        if not keep:
            f.seek(size * count, 1)
            return count
        raw = f.read(size * count)
        return list(struct.unpack(f"<{count}{fmt[1]}", raw))
    if itype == _STRING:
        if not keep:
            for _ in range(count):
                _skip_string(f)
            return count
        return [_string(f) for _ in range(count)]

    raise GGUFError(f"вложенный массив у «{name}»")

def read(path: str | Path, tokens: bool = False) -> GGUF:

    path = Path(path).expanduser()
    with path.open("rb") as f:
        if f.read(4) != b"GGUF":
            raise GGUFError(f"{path.name}: не GGUF")
        out = GGUF(path=path, version=_read(f, "<I"))
        n_tensors = _read(f, "<Q")
        n_meta = _read(f, "<Q")
        for _ in range(n_meta):
            name = _string(f)
            out.meta[name] = _value(f, _read(f, "<I"), name, tokens)
        for _ in range(n_tensors):
            out.tensors.append(_string(f))
            dims = _read(f, "<I")
            f.seek(8 * dims + 4 + 8, 1)
    return out
