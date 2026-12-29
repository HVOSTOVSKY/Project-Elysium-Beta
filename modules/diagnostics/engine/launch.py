"""Plan additional command-line options for llama-server."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .caps import Caps

DRAFT_MAX = 3

RAM_RESERVE_MB = 3072
CACHE_RAM_CEIL_MB = 8192
CACHE_RAM_FLOOR_MB = 512

COMPUTE_PER_LOGIT_ROW = 1.45
UBATCH = 512

VRAM_SLACK_MB = 300

@dataclass
class Plan:
    """Record launch arguments and the reasoning behind them."""
    args: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    spec: str = ""

    replace: dict[str, str] = field(default_factory=dict)

    def apply(self, cmd: list[str]) -> None:
        """Apply the launch plan to the supervisor command in place."""
        for flag, value in self.replace.items():
            if flag in cmd and cmd.index(flag) + 1 < len(cmd):
                cmd[cmd.index(flag) + 1] = value
        cmd.extend(self.args)

def _has(args: list[str], *flags: str) -> bool:
    return any(a in flags or any(a.startswith(f + "=") for f in flags)
               for a in args)

def _value(args: list[str], *flags: str) -> str:
    for i, a in enumerate(args):
        if a in flags and i + 1 < len(args):
            return args[i + 1]
        for f in flags:
            if a.startswith(f + "="):
                return a.split("=", 1)[1]
    return ""

def _draft_cache(present: list[str]) -> list[str]:

    k = _value(present, "--cache-type-k", "-ctk") or "q8_0"
    v = _value(present, "--cache-type-v", "-ctv") or "q8_0"
    return ["--spec-draft-type-k", k, "--spec-draft-type-v", v]

def speculation(caps: Caps, want: str, verdict: str, draft_max: int = 0,
                present: list[str] | None = None) -> tuple[list[str], str, str]:

    want = (want or "auto").strip().lower()
    if want in ("off", "none", "no", "false"):
        return [], "", "спекуляция выключена настройкой"
    n = str(draft_max or DRAFT_MAX)
    if want != "auto":
        return (["--spec-type", want, "--spec-draft-n-max", n], want,
                f"спекуляция {want} — задано настройкой")
    if not caps.mtp:
        return [], "", "у весов нет головы MTP — угадывать нечем"
    if caps.experts:
        return [], "", ("MoE: проверка угаданного будит лишних экспертов, "
                        "MTP не быстрее (замер 29.09) — не включаю")
    if verdict == "off":
        return [], "", ("MTP у этих весов не окупилась по замеру — "
                        "выключена (сбросить: engine_reset)")
    return (["--spec-type", "draft-mtp", "--spec-draft-n-max", n]
            + _draft_cache(present or []),
            "draft-mtp", f"MTP: модель сама угадывает до {n} токенов")

def mtp_layers(caps: Caps, ctx: int, cache_type: str = "q8_0",
               ubatch: int = UBATCH) -> int:

    from .caps import CACHE_BYTES
    if not caps.mtp or caps.layers <= 0:
        return 0
    kv = ctx * caps.kv_heads * (caps.key_len + caps.value_len) \
        * CACHE_BYTES.get(cache_type, 2.0)
    compute = ubatch * caps.vocab * 4 * COMPUTE_PER_LOGIT_ROW
    need_mb = (kv + compute) / 2**20 - VRAM_SLACK_MB
    layer_mb = caps.size / (caps.layers + caps.nextn) / 2**20
    if need_mb <= 0 or layer_mb <= 0:
        return 0
    return int(-(-need_mb // layer_mb))

def _gpu_room(caps: Caps, present: list[str], plan: Plan) -> None:

    raw = _value(present, "--n-gpu-layers", "-ngl", "--gpu-layers")
    try:
        ngl = int(raw)
    except ValueError:
        return
    if ngl <= 0 or ngl >= caps.layers:
        return
    ctx = int(_value(present, "--ctx-size", "-c") or 0) or caps.ctx_train
    give = mtp_layers(caps, ctx, _value(present, "--cache-type-k", "-ctk")
                      or "q8_0")
    if give <= 0:
        return
    new = max(0, ngl - give)
    flag = next(f for f in ("--n-gpu-layers", "-ngl", "--gpu-layers")
                if f in present)
    plan.replace[flag] = str(new)
    plan.notes.append(f"слоёв на карте {ngl} → {new}: место черновому "
                      f"контексту MTP (его KV и буферы разбора)")

def cache_ram(caps: Caps, total_mb: int, want: int) -> tuple[list[str], str]:

    if want >= 0:
        return (["--cache-ram", str(want)],
                f"кэш промптов {want} МБ — задано настройкой")
    if total_mb <= 0:
        return (["--cache-ram", "0"],
                "доступная память неизвестна — кэш промптов выключен")
    budget = total_mb - caps.size // 2**20 - RAM_RESERVE_MB
    budget = min(CACHE_RAM_CEIL_MB, budget // 256 * 256)
    if budget < CACHE_RAM_FLOOR_MB:
        return (["--cache-ram", "0"],
                f"кэш промптов выключен: веса {caps.size / 2**30:.1f} ГБ, "
                f"доступно {total_mb / 1024:.1f} ГБ — места нет")
    return (["--cache-ram", str(budget)],
            f"кэш промптов {budget / 1024:.1f} ГБ (доступно "
            f"{total_mb / 1024:.1f} − веса {caps.size / 2**30:.1f} − запас)")

def plan(caps: Caps, present: list[str], *, speculative: str = "auto",
         verdict: str = "", draft_max: int = 0, total_mb: int = 0,
         cache_mb: int = -1) -> Plan:
    """Determine which options to add to the supervisor command."""
    out = Plan()
    if _has(present, "--spec-type", "--model-draft", "-md",
            "--spec-draft-model"):
        out.notes.append("спекуляция задана в extra_args — не трогаю")
    else:
        args, kind, note = speculation(caps, speculative, verdict, draft_max,
                                       present)
        out.args += args
        out.spec = kind
        out.notes.append(note)
        if kind == "draft-mtp":
            _gpu_room(caps, present, out)
    if _has(present, "--cache-ram", "-cram"):
        out.notes.append("кэш промптов задан в extra_args — не трогаю")
    else:
        args, note = cache_ram(caps, total_mb, cache_mb)
        out.args += args
        out.notes.append(note)
    return out

def lighten(cmd: list[str], plan: Plan) -> str:

    if not plan.spec:
        return ""
    for flag in ("--n-gpu-layers", "-ngl", "--gpu-layers"):
        if flag in cmd:
            try:
                layers = int(plan.replace.get(flag) or cmd[cmd.index(flag) + 1])
            except (IndexError, ValueError):
                return ""
            if layers <= 1 or layers >= 99:
                return ""
            plan.replace[flag] = str(layers - 1)
            return (f"слоёв на карте {layers} → {layers - 1}: с прежним "
                    f"числом сервер не поднялся")
    return ""

def available_ram_mb() -> int:
    """Return Linux MemAvailable or zero when unavailable."""
    try:
        with Path("/proc/meminfo").open(encoding="ascii") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        pass
    return 0
