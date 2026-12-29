"""Infer model capabilities from GGUF metadata."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .gguf import GGUF, read

QUANTS = {0: "F32", 1: "F16", 7: "Q8_0", 10: "Q2_K", 11: "Q3_K_S",
          12: "Q3_K_M", 13: "Q3_K_L", 14: "Q4_K_S", 15: "Q4_K_M", 16: "Q5_K_S",
          17: "Q5_K_M", 18: "Q6_K", 19: "IQ2_XXS", 20: "IQ2_XS", 22: "IQ3_XS",
          23: "IQ3_XXS", 24: "IQ1_S", 25: "IQ4_NL", 26: "IQ3_S", 27: "IQ3_M",
          28: "IQ2_S", 29: "IQ2_M", 30: "IQ4_XS", 32: "BF16"}

CACHE_BYTES = {"f32": 4.0, "f16": 2.0, "bf16": 2.0, "q8_0": 34 / 32,
               "q5_1": 24 / 32, "q5_0": 22 / 32, "q4_1": 20 / 32,
               "q4_0": 18 / 32, "iq4_nl": 18 / 32}

@dataclass(frozen=True)
class Caps:
    path: str
    size: int
    arch: str
    layers: int
    nextn: int
    attn_layers: int
    hybrid: bool
    kv_heads: int
    key_len: int
    value_len: int
    ctx_train: int
    experts: int
    tokenizer: str
    vocab: int
    label: str = ""
    quant: str = ""

    @property
    def mtp(self) -> bool:
        return self.nextn > 0

    def kv_bytes(self, tokens: int, cache_type: str = "q8_0") -> int:
        """Estimate token cache memory excluding SSM state."""
        per = CACHE_BYTES.get(cache_type, 2.0)
        return int(tokens * self.attn_layers * self.kv_heads
                   * (self.key_len + self.value_len) * per)

    def line(self) -> str:
        """Summarize model capabilities in one line."""
        bits = [self.arch or "?", f"{self.layers} слоёв"]
        if self.hybrid:
            bits.append(f"гибрид: внимание в {self.attn_layers}")
        if self.experts:
            bits.append(f"MoE {self.experts} экспертов")
        bits.append("MTP есть" if self.mtp else "MTP нет")
        bits.append(f"{self.size / 2**30:.1f} ГБ")
        return ", ".join(bits)

def _attention_layers(g: GGUF, layers: int) -> tuple[int, bool]:

    interval = g.key("full_attention_interval")
    ssm = any(k.startswith(f"{g.arch}.ssm.") for k in g.meta)
    if isinstance(interval, int) and interval > 1:
        return max(1, layers // interval), True
    return layers, ssm

def _heads(value) -> int:

    if isinstance(value, (list, tuple)):
        return max((int(x) for x in value if x), default=0)
    return int(value or 0)

def of(g: GGUF) -> Caps:
    blocks = int(g.key("block_count", 0) or 0)
    declared = int(g.key("nextn_predict_layers", 0) or 0)

    heads = {m.group(1) for name in g.tensors
             if (m := re.match(r"blk\.(\d+)\.nextn\.", name))}
    nextn = declared if declared and heads else 0
    layers = blocks - nextn
    attn, hybrid = _attention_layers(g, layers)
    tokens = g.meta.get("tokenizer.ggml.tokens")
    vocab = tokens if isinstance(tokens, int) else len(tokens or [])
    return Caps(
        path=str(g.path), size=g.path.stat().st_size, arch=g.arch,
        layers=layers, nextn=nextn, attn_layers=attn, hybrid=hybrid,
        kv_heads=_heads(g.key("attention.head_count_kv", 0)),
        key_len=int(g.key("attention.key_length", 0) or 0),
        value_len=int(g.key("attention.value_length", 0) or 0),
        ctx_train=int(g.key("context_length", 0) or 0),
        experts=int(g.key("expert_count", 0) or 0),
        tokenizer=str(g.meta.get("tokenizer.ggml.model") or ""),
        vocab=vocab, label=str(g.meta.get("general.size_label") or ""),
        quant=QUANTS.get(int(g.meta.get("general.file_type", -1) or -1), ""))

_CACHE: dict[tuple[str, int, float], Caps] = {}

def probe(path: str | Path) -> Caps:

    p = Path(path).expanduser()
    stat = p.stat()
    key = (str(p), stat.st_size, stat.st_mtime)
    if key not in _CACHE:
        _CACHE[key] = of(read(p))
    return _CACHE[key]
