"""Add multi-token prediction blocks to a compatible GGUF file."""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path

import gguf


def field(reader: gguf.GGUFReader, key: str):
    f = reader.get_field(key)
    return None if f is None else f.contents()


def check_family(
    target: gguf.GGUFReader, donor: gguf.GGUFReader
) -> tuple[str, int, int]:
    """Return the architecture, target block count and donor MTP layer count."""
    arch = field(target, "general.architecture")
    if target.endianess != donor.endianess:
        sys.exit("У моделей разный порядок байтов")
    if not arch or arch != field(donor, "general.architecture"):
        sys.exit(f"разные архитектуры: {arch} и {field(donor, 'general.architecture')}")
    for key in (
        "embedding_length",
        "attention.head_count",
        "attention.head_count_kv",
        "feed_forward_length",
    ):
        a, b = field(target, f"{arch}.{key}"), field(donor, f"{arch}.{key}")
        if a is None or a != b:
            sys.exit(f"{key}: {a} у цели, {b} у донора — не одно семейство")
    nextn = int(field(donor, f"{arch}.nextn_predict_layers") or 0)
    if nextn <= 0:
        sys.exit("у донора нет головы MTP (nextn_predict_layers)")
    if field(target, f"{arch}.nextn_predict_layers"):
        sys.exit("у цели голова уже есть")
    blocks = int(field(target, f"{arch}.block_count"))
    if (
        blocks <= 0
        or nextn > len(donor.tensors)
        or int(field(donor, f"{arch}.block_count")) != blocks + nextn
    ):
        sys.exit("число слоёв донора без головы не совпадает с целью")
    for reader, depth in ((target, blocks), (donor, blocks + nextn)):
        layers = {
            t.name.split(".", 2)[1]
            for t in reader.tensors
            if t.name.startswith("blk.") and t.name.count(".") >= 2
        }
        if depth > len(reader.tensors) or layers != {str(i) for i in range(depth)}:
            sys.exit("Список блоков не совпадает с метаданными модели")
        if any(t.data.nbytes != t.n_bytes for t in reader.tensors):
            sys.exit("Неполный тензор GGUF")
    t_tokens = target.get_field("tokenizer.ggml.tokens")
    d_tokens = donor.get_field("tokenizer.ggml.tokens")
    if t_tokens is None or d_tokens is None or len(t_tokens.data) != len(d_tokens.data):
        sys.exit("словари разной длины — голова будет угадывать чужие токены")
    if not t_tokens.data or any(
        bytes(t_tokens.parts[i]) != bytes(d_tokens.parts[j])
        for i, j in zip(t_tokens.data, d_tokens.data, strict=True)
    ):
        sys.exit("Содержимое или порядок токенов не совпадают")
    return arch, blocks, nextn


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("target")
    ap.add_argument("donor")
    ap.add_argument("output")
    args = ap.parse_args()

    output = Path(args.output)
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    target = gguf.GGUFReader(args.target)
    donor = gguf.GGUFReader(args.donor)
    arch, blocks, nextn = check_family(target, donor)
    expected = {f"blk.{i}" for i in range(blocks, blocks + nextn)}
    heads = [
        t
        for t in donor.tensors
        if t.name.count(".") >= 2 and ".".join(t.name.split(".", 2)[:2]) in expected
    ]
    if {".".join(t.name.split(".", 2)[:2]) for t in heads} != expected:
        sys.exit("У донора нет тензоров для всех заявленных слоёв MTP")
    print(
        f"{arch}: {blocks} блоков, пересаживаю {len(heads)} тензоров "
        f"головы ({sum(t.n_bytes for t in heads) / 2**20:.0f} МБ)"
    )

    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".mtp-") as folder:
        staged = Path(folder) / "model.gguf"
        with closing(
            gguf.GGUFWriter(staged, arch=arch, endianess=target.endianess)
        ) as writer:
            for f in target.fields.values():
                if f.name in (
                    "general.architecture",
                    f"{arch}.nextn_predict_layers",
                ) or f.name.startswith("GGUF."):
                    continue
                kind = f.types[0]
                sub = f.types[-1] if kind == gguf.GGUFValueType.ARRAY else None
                value = f.contents()
                if f.name == f"{arch}.block_count":
                    value = blocks + nextn
                elif f.name == "general.name":
                    value = f"{value} + MTP"
                writer.add_key_value(f.name, value, kind, sub_type=sub)
            writer.add_key_value(
                f"{arch}.nextn_predict_layers", nextn, gguf.GGUFValueType.UINT32
            )

            tensors = list(target.tensors) + heads
            for t in tensors:
                writer.add_tensor_info(
                    t.name, t.data.shape, t.data.dtype, t.data.nbytes, t.tensor_type
                )
            writer.write_header_to_file()
            writer.write_kv_data_to_file()
            writer.write_ti_data_to_file()
            total = sum(t.n_bytes for t in tensors)
            done, started = 0, time.time()
            for t in tensors:
                writer.write_tensor_data(t.data)
                done += t.n_bytes
                if (
                    done == total
                    or t is tensors[-1]
                    or int(done / total * 20) != int((done - t.n_bytes) / total * 20)
                ):
                    print(
                        f"  {done / total:.0%}  {done / 2**30:.1f} ГБ  "
                        f"{time.time() - started:.0f} с",
                        flush=True,
                    )
        os.link(staged, output)
    print(f"готово: {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
