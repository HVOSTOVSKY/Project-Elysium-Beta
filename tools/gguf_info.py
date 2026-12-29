"""Inspect GGUF model metadata without loading weights."""

import struct
import sys
from pathlib import Path

TYPES = {
    0: "B",
    1: "b",
    2: "H",
    3: "h",
    4: "I",
    5: "i",
    6: "f",
    7: "?",
    8: "str",
    9: "arr",
    10: "Q",
    11: "q",
    12: "d",
}


def read(f, fmt):
    size = struct.calcsize(fmt)
    raw = f.read(size)
    if len(raw) != size:
        raise ValueError("Оборвано числовое поле GGUF")
    return struct.unpack(fmt, raw)[0]


def read_string(f):
    n = read(f, "<Q")
    if n > 64 * 1024 * 1024:
        raise ValueError("Слишком длинная строка метаданных GGUF")
    raw = f.read(n)
    if len(raw) != n:
        raise ValueError("Оборвана строка GGUF")
    return raw.decode("utf-8", "replace")


def read_value(f, vtype, depth=0):
    if depth > 32 or vtype not in TYPES:
        raise ValueError("Неизвестный тип поля или чрезмерная вложенность GGUF")
    t = TYPES.get(vtype)
    if t == "str":
        return read_string(f)
    if t == "arr":
        itype = read(f, "<I")
        n = read(f, "<Q")
        out = [read_value(f, itype, depth + 1) for _ in range(min(n, 6))]
        if n > 6:
            for _ in range(n - 6):
                read_value(f, itype, depth + 1)
            out.append(f"… всего {n}")
        return out
    fmt = {
        "B": "<B",
        "b": "<b",
        "H": "<H",
        "h": "<h",
        "I": "<I",
        "i": "<i",
        "f": "<f",
        "?": "<?",
        "Q": "<Q",
        "q": "<q",
        "d": "<d",
    }[t]
    return read(f, fmt)


def inspect(path: Path) -> dict:
    with path.open("rb") as f:
        magic = f.read(4)
        if magic != b"GGUF":
            return {"error": f"не GGUF: {magic!r}"}
        version = read(f, "<I")
        if version not in (2, 3):
            raise ValueError(f"Версия GGUF {version} не поддерживается")
        n_tensors = read(f, "<Q")
        n_kv = read(f, "<Q")
        kv = {}
        for _ in range(n_kv):
            key = read_string(f)
            vtype = read(f, "<I")
            kv[key] = read_value(f, vtype)
    keep = (
        "block_count",
        "expert",
        "attention.head",
        "embedding_length",
        "context_length",
        "architecture",
        "general.name",
        "file_type",
        "feed_forward",
        "key_length",
        "value_length",
    )
    out = {k: v for k, v in kv.items() if any(s in k for s in keep)}
    out["_tensors"] = n_tensors
    out["_gguf_version"] = version
    return out


def main() -> int:
    status = 0
    for arg in sys.argv[1:]:
        p = Path(arg)
        try:
            print(f"\n=== {p.name} ({p.stat().st_size / 2**30:.1f} ГБ)")
            values = inspect(p)
            if "error" in values:
                status = 1
            for k, v in sorted(values.items()):
                print(f"  {k:44} {v}")
        except (OSError, ValueError) as exc:
            print(f"{p.name} — {exc}", file=sys.stderr)
            status = 1
    return status


if __name__ == "__main__":
    raise SystemExit(main())
