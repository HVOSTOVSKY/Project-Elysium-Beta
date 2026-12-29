"""Read user Serum FXP and SerumPreset files into Siren parameters."""

import json
import math
import struct
import zlib

if __package__:
    from . import serum2
else:
    import sys
    from importlib import import_module
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    serum2 = import_module("serum2")

MAX_FILE = 32 << 20
MAX_RAW = 8 << 20
_BEATS = (32, 16, 8, 4, 2, 1, 0.5, 1 / 3, 0.25, 1 / 6, 0.125, 0.75, 1.5, 3)
_WARP = {
    "kSync": 1,
    "kBendPos": 2,
    "kBendNeg": 3,
    "kPWM": 4,
    "kMirror": 5,
    "kAsym": 6,
    "kQuantize": 7,
    "kFM_OSC": 8,
    "kRM_OSC": 9,
    "kFM_SUB": 10,
    "kPD_OSC": 11,
    "kPD_SUB": 12,
    "kPD_SELF": 13,
    "kAM_OSC": 14,
    "kAM_SUB": 15,
    "kFM_NOISE": 16,
    "kDistTube": 17,
    "kDistSoft": 18,
    "kDistSoftSat": 18,
    "kDistClip": 19,
    "kDistFold": 20,
}
_DEST = {
    "TablePos": 1,
    "Pitch": 2,
    "Warp": 3,
    "Warp2": 4,
    "Volume": 5,
    "Pan": 6,
    "Detune": 7,
}
_FILTER = {"Freq": 19, "Reso": 20, "Drive": 21, "Mix": 22}

def _limit(value, lo=0.0, hi=1.0):
    if type(value) not in (float, int) or not math.isfinite(value):
        raise ValueError("нечисловой параметр")
    return max(lo, min(hi, value))

def _table(path):
    name = str(path).casefold()
    for index, words in enumerate(
        (
            ("pulse", "pwm", "square"),
            ("harm", "additive", "opl"),
            ("vow", "vocal", "formant"),
            ("growl", "monster", "bass"),
            ("metal", "bell"),
            ("sync",),
            ("fold",),
            ("screech",),
        )
    ):
        if any(word in name for word in words):
            return index + 1
    return 0

def _slot(out, i, src, dst, amount, bi):
    if not src or not dst or i > 64:
        return i
    out.update(
        {
            f"m{i}_src": src,
            f"m{i}_dst": dst,
            f"m{i}_amt": _limit(amount, -1, 1),
            f"m{i}_bi": int(bool(bi)),
        }
    )
    return i + 1

def _sync(beats):
    return 1 + min(range(len(_BEATS)), key=lambda i: abs(math.log2(beats / _BEATS[i])))

def _envelope(out, i, a, h, d, s, r):
    out.update(
        {
            f"e{i}_a": _limit(a, 0.0005, 10),
            f"e{i}_h": _limit(h, 0, 5),
            f"e{i}_d": _limit(d, 0.001, 10),
            f"e{i}_s": _limit(s),
            f"e{i}_r": _limit(r, 0.001, 15),
        }
    )

def _legacy(data, out, warnings):
    if (
        data[8:12] != b"FPCh"
        or data[16:20] != b"XfsX"
        or len(data) < 62
        or int.from_bytes(data[56:60], "big") != len(data) - 60
    ):
        raise ValueError("ожидался FXP Xfer Serum с полным блоком программы")
    z = zlib.decompressobj()
    raw = z.decompress(data[60:], MAX_RAW + 1)

    if not z.eof or not 0x4008 <= len(raw) <= MAX_RAW:
        raise ValueError("неподдерживаемая версия FXP")
    v = struct.unpack_from("<228f", raw, 0x3460)
    for key, n, offset in (("a", 1, 0x3C08), ("b", 14, 0x3E08)):
        table = raw[offset : offset + 512].split(b"\0")[0].decode("utf8", "replace")
        settings = {
            "level": _limit(v[n]),
            "pan": 2 * _limit(v[n + 1]) - 1,
            "oct": round(8 * _limit(v[n + 2]) - 4),
            "semi": round(24 * _limit(v[n + 3]) - 12),
            "fine": 200 * _limit(v[n + 4]) - 100,
            "uni": round(15 * _limit(v[n + 5])) + 1,
            "det": _limit(v[n + 6]),
            "blend": _limit(v[n + 7]),
            "pos": _limit(v[n + 10]),
            "rand": _limit(v[n + 11]),
            "phase": _limit(v[n + 12]),
            "table": _table(table),
        }
        out.update({key + "_" + k: x for k, x in settings.items()})
    for key, i in zip(("a", "b", "noise", "sub", "f1"), range(212, 217), strict=True):
        out[key + "_on"] = int(v[i] >= 0.5)
    out.update(
        f1_cut=20 * 1000 ** _limit(v[45]),
        f1_res=_limit(v[46]),
        f1_drive=_limit(v[47]),
        f1_mix=_limit(v[49]),
        sub_level=_limit(v[33]),
        noise_level=_limit(v[27]),
    )
    for i, n in enumerate((35, 51, 56), 1):
        a, h, d, s, r = map(_limit, v[n : n + 5])
        _envelope(out, i, 32 * a**4, 32 * h**4, 32 * d**4, s, 32 * r**4)
    for i in range(4):
        out[f"l{i + 1}_sync"] = _sync(2 ** ((0.5 - _limit(v[61 + i])) * 14.25))
    dest = {
        1: 5,
        2: 6,
        7: 7,
        11: 1,
        14: 13,
        15: 14,
        20: 15,
        24: 9,
        27: 18,
        33: 17,
        45: 19,
        46: 20,
        47: 21,
        49: 22,
    }
    slot = 1
    for base in range(0, 640, 40):
        source = struct.unpack_from("<H", raw, base + 20)[0]
        src = {2: 4, 3: 1, 4: 2}.get(source, source if 5 <= source <= 12 else 0)
        dst = dest.get(struct.unpack_from("<H", raw, base + 26)[0])
        slot = _slot(
            out,
            slot,
            src,
            dst,
            struct.unpack_from("<f", raw, base + 4)[0],
            raw[base + 12],
        )
    for key, enabled, mix in (("ch", 157, 116), ("dl", 158, 124), ("hyp", 163, 147)):
        if v[enabled] >= 0.5:
            out[f"fx_{key}_on"] = 1
            out[f"fx_{key}_mix"] = _limit(v[mix])
    warnings.append(
        "FXP: огибающие, синхронизация и фильтр приближены, warp и часть матрицы пропущены."
    )

def _unpack(data):
    try:
        import cbor2
        try:
            from compression import zstd
        except ImportError:
            from backports import zstd
    except ImportError:
        raise ValueError("Для Serum 2 нужны cbor2 версии 6.3 или новее и backports.zstd при Python до 3.14.") from None
    n = 17 + int.from_bytes(data[9:17], "little")
    if n > len(data) - 8 or not isinstance(json.loads(data[17:n]), dict):
        raise ValueError("повреждены метаданные Serum 2")
    size, kind = struct.unpack_from("<II", data, n)
    if kind != 2 or not 0 < size <= MAX_RAW:
        raise ValueError("неизвестный формат или слишком большой патч")
    try:
        dec = zstd.ZstdDecompressor(
            options={zstd.DecompressionParameter.window_log_max: 23}
        )
        raw = dec.decompress(data[n + 8 :], size + 1)
        if len(raw) != size or not dec.eof or dec.unused_data:
            raise ValueError("неверный размер данных")
        return cbor2.loads(raw, max_depth=32, allow_duplicate_keys=False)
    except (zstd.ZstdError, cbor2.CBORDecodeError) as fault:
        raise ValueError("повреждён блок Serum 2") from fault

def _plain(module):
    values = module.get("plainParams", {})
    return (
        {k.removeprefix("kParam"): v for k, v in values.items()}
        if isinstance(values, dict)
        else {}
    )

def _modern(state, out, warnings, library, cache):
    if not isinstance(state, dict) or "Oscillator0" not in state:
        raise ValueError("это не пресет синтезатора Serum 2")
    for n, key in enumerate(("a", "b", "c")):
        osc = state.get(f"Oscillator{n}", {})
        v = _plain(osc)
        wt = osc.get(f"WTOsc{n}", {})
        w = _plain(wt)
        enabled = int(v.get("Enable", n == 0) == 1)
        settings = {
            "on": enabled,
            "level": _limit(v.get("Volume", 0.75)),
            "pan": _limit(v.get("Pan", 0) / 50, -1, 1),
            "oct": _limit(v.get("Octave", 0), -4, 4),
            "semi": _limit(
                v.get("Pitch", 0) + v.get("CoarsePit", 0),
                -24 if n == 2 else -48,
                24 if n == 2 else 48,
            ),
            "fine": _limit(v.get("Fine", 0), -100, 100),
            "uni": round(_limit(v.get("Unison", 1), 1, 16)),
            "det": _limit(v.get("Detune", 0.25)),
            "stereo": _limit(v.get("DetuneWid", 80) / 100),
            "pos": _limit((w.get("TablePos", 1) - 1) / 255),
            "table": 0,
            "rand": _limit(w.get("RandomPhase", 100) / 100),
            "phase": _limit(w.get("InitialPhase", 0) / 360),
        }
        for suffix in ("", "2"):
            settings["warp" + suffix] = _WARP.get(w.get("WarpMenu" + suffix), 0)
            if enabled and w.get("WarpMenu" + suffix) and not settings["warp" + suffix]:
                warnings.append(
                    f"{key.upper()} · пропущен Warp {w['WarpMenu' + suffix]}"
                )
            settings["wamt" + suffix] = _limit(w.get("Warp" + suffix, 0))
        out.update({key + "_" + k: x for k, x in settings.items()})
    for index, key in ((3, "noise"), (4, "sub")):
        osc = _plain(state.get(f"Oscillator{index}", {}))
        out[key + "_on"] = int(osc.get("Enable") == 1)
        out[key + "_level"] = _limit(osc.get("Volume", 0.75)) * (
            0.35 if index == 3 else 1.0
        )
        if index == 4:
            shape = _plain(state.get("Oscillator4", {}).get("SubOsc4", {})).get("Shape")
            out["sub_shape"] = {
                "kTriangle": 1,
                "kSquare": 2,
                "kRoundRect": 2,
                "kPulse": 2,
                "kSaw": 1,
            }.get(shape, 0)
            out["sub_oct"] = _limit(osc.get("Octave", -1), -2, 0)
    for n in range(4):
        e = _plain(state.get(f"Env{n}", {}))
        _envelope(
            out,
            n + 1,
            e.get("Attack", 0.001),
            e.get("Hold", 0),
            e.get("Decay", 1),
            e.get("Sustain", 1),
            e.get("Release", 0.015),
        )
    g = _plain(state.get("Global0", {}))
    out.update(
        mono=int(g.get("MonoToggle") == 1),
        legato=int(g.get("Legato") == 1),
        poly=round(_limit(g.get("PolyCount", 16), 1, 32)),
        wheel=_limit(g.get("ModWheel", 0) / 100),
        vol=_limit(g.get("MasterVolume", 0.8), 0, 1.5),
        glide=_limit(g.get("PortamentoTime", 0), 0, 2),
    )
    for n in (0, 1):
        v = _plain(state.get(f"VoiceFilter{n}", {}))
        kind = serum2.filter_kind(v.get("Type", "MgL12"))
        for k, x in {
            "on": int(v.get("Enable") == 1),
            "cut": 20 * 1000 ** _limit(v.get("Freq", 0.5)),
            "res": _limit(v.get("Reso", 15) / 100),
            "drive": _limit(v.get("Drive", 0) / 100),
            "type": kind,
            "key": _limit(v.get("KeyTrack", 0)),
            "mix": _limit(v.get("Wet", 100) / 100),
        }.items():
            out[f"f{n + 1}_{k}"] = x
    for n in range(8):
        lfo = state.get(f"LFO{n}", {})
        v = _plain(lfo)
        prefix = f"l{n + 1}_"
        rate = _limit(v.get("Rate", 2), 0.01, 40)
        out[prefix + "mode"] = {"Free": 0, "Envelope": 2}.get(v.get("Mode"), 1)
        out[prefix + "rate"] = rate
        out[prefix + "sync"] = _sync(2 / rate) if v.get("BeatSync", 1) else 0
        curve = lfo.get("curveData", {})
        xs, ys = curve.get("xVals", []), curve.get("yVals", [])
        curves = curve.get("curveVals", [])
        count = curve.get("numPoints", len(xs))
        if 2 <= count <= min(len(xs), len(ys)):
            xs, ys, curves = xs[:count], ys[:count], curves[:count]
        if len(xs) == len(ys) and len(xs) > 16:
            indices = [round(i * (len(xs) - 1) / 15) for i in range(16)]
            xs, ys = ([a[i] for i in indices] for a in (xs, ys))
            curves = []
            warnings.append(f"LFO {n + 1} · сокращён до 16 точек")
        if 2 <= len(xs) == len(ys) <= 16:
            out[prefix + "shape"] = 18
            out[prefix + "n"] = len(xs)
            for i, (x, y) in enumerate(zip(xs, ys, strict=True), 1):
                out[prefix + "x" + str(i)] = _limit(x)
                out[prefix + "y" + str(i)] = 1 - _limit(y)
                if i <= len(curves):
                    out[prefix + "c" + str(i)] = 2 * _limit(curves[i - 1]) - 1
    for i in range(8):
        out[f"mc{i + 1}"] = _limit(
            _plain(state.get(f"Macro{i}", {})).get("Value", 0) / 100
        )
    fx, skipped, slots, partial = serum2.effects(state, out, _plain, _limit)
    serum2.paths(state, out, slots, _plain, _limit, partial)
    kept, lost = _matrix(state, out, slots)
    targets = {out.get(f"m{j}_dst") for j in range(1, kept + 1)}
    for i, key in enumerate(("a", "b", "c", "noise", "sub")):
        route = _plain(state.get(f"RoutingSlot{i}", {}))
        if route.get("RoutingDest") == "kRoutingDestMaster":
            out[key + "_route"] = 3
        elif route.get("RoutingDest") == "kRoutingDestFilter":
            out[key + "_route"] = 1 if route.get("Filter", 0) == 1 else 0
        elif route.get("RoutingDest") == "kRoutingDestDirect":
            out[key + "_route"] = 4
        elif route.get("RoutingDest") == "kRoutingDestNone" and any(
            out.get(f"send{j}_{i}") or (92 + i + 7 * (j - 1)) in targets for j in (1, 2)
        ):
            out[key + "_route"] = 5
    if _plain(state.get("Arp0", {})).get("Enabled"):
        warnings.append("Арпеджиатор не перенесён.")
    status = f"Сайрен · модуляции {kept} · FX {len(fx)}"
    if skipped or lost:
        status += f" · пропущено {len(lost)} мод. и {len(skipped)} FX"
    if partial:
        groups = []
        if any(not p.startswith("LFO") for p in partial):
            groups.append("FX")
        if any(p.startswith("LFO") for p in partial):
            groups.append("LFO")
        status += " · упрощены " + " и ".join(groups)
    warnings.insert(0, status)
    return {
        "partial_effects": partial,
        "unmapped": [{
            "slot": n,
            "module": state[f"ModSlot{n - 1}"].get("destModuleTypeString"),
            "index": state[f"ModSlot{n - 1}"].get("destModuleID", 0),
            "parameter": state[f"ModSlot{n - 1}"].get("destModuleParamName"),
        } for n in lost],
        "modulations": kept,
        "skipped_modulations": lost,
        "effects": fx,
        "skipped_effects": skipped,
    }

def _source_id(index):
    if 6 <= index <= 13:
        return index - 1
    if 25 <= index <= 32:
        return index - 9
    return {1: 24, 2: 4, 3: 1, 4: 2, 5: 3, 16: 13, 17: 14}.get(index, 0)

def _matrix(state, out, slots):
    slot = 1
    lost = []
    for n in range(64):
        mod = state.get(f"ModSlot{n}", {})
        pair = mod.get("source") or [0]
        source = pair[0]
        if not source or not mod.get("destModuleParamName"):
            continue
        src = slots.get(("axis", source), _source_id(source))
        via = slots.get(("axis", pair[1]), _source_id(pair[1])) if len(pair) > 1 else 0
        kind, ix = mod.get("destModuleTypeString"), mod.get("destModuleID", 0)
        param = mod["destModuleParamName"].removeprefix("kParam")
        v = _plain(mod)
        amt = v.get("Amount", 0) / 100
        if not amt or v.get("Bypass"):
            continue
        dst = 0
        if kind in ("Oscillator", "WTOsc"):
            if param == "Octave":
                amt *= 8 * 12 / 96
                param = "Pitch"
            if param == "Fine":
                amt *= 2 / 96
                param = "Pitch"
            if ix in (0, 1):
                dest = {**_DEST, "Position": 1, "CoarsePit": 2, "DetuneWid": 8}.get(
                    param
                )
                if dest:
                    dst = dest + 8 * ix
            elif ix == 2:
                dst = {
                    "TablePos": 38,
                    "Position": 38,
                    "Pitch": 41,
                    "CoarsePit": 41,
                    "Volume": 42,
                    "Warp": 74,
                    "Pan": 86,
                }.get(param, 0)
            elif param == "Volume":
                dst = {3: 18, 4: 17}.get(ix, 0)
        elif kind == "VoiceFilter" and ix in (0, 1) and param == "Wet":
            dst = 22 + 4 * ix
        elif kind == "VoiceFilter" and ix in (0, 1) and param in _FILTER:
            dst = _FILTER[param] + 4 * ix
        elif kind == "LFO" and param == "Rate" and 0 <= ix < 8:
            dst = 30 + ix
        elif kind == "Macro" and param == "Value" and 0 <= ix < 8:
            dst = 49 + ix
        elif kind == "Env":
            if ix == 0:
                dst = {"Attack": 43, "Decay": 44, "Sustain": 45, "Release": 46}.get(
                    param, 0
                )
            elif ix == 1:
                dst = {"Attack": 47, "Decay": 48}.get(param, 0)
        elif kind == "LFOPointModBus" and param == "Value":
            dst = slots.get(("point", ix), 0)
        elif kind == "Global" and param == "VoiceAmp":
            dst = 28
        elif kind == "Global" and param == "MasterTuning":
            dst = 85
        elif kind.startswith("FX") or kind == "RoutingSlot":
            dst = serum2.target(slots, kind, ix, param)
        if len(pair) > 1 and pair[1] and not via:
            src = 0
        if via and v.get("AuxInverted") and src and dst:

            if slot >= 64:
                lost.append(n + 1)
                continue
            slot = _slot(out, slot, src, dst, amt, v.get("Bipolar", 0))
            amt = -amt
        after = _slot(out, slot, src, dst, amt, v.get("Bipolar", 0))
        if via and after != slot:
            out[f"m{slot}_via"] = via
        if slot == after:
            lost.append(n + 1)
        slot = after
    return slot - 1, lost

def convert(data: bytes, *, library=None, cache=None) -> dict:
    if not 60 <= len(data) <= MAX_FILE:
        raise ValueError("размер пресета вне допустимых границ")
    out = {"fx_out": -4.0, "fx_clip_on": 1, "fx_clip_ceil": -1.0}
    warnings = [
        "Приближённый импорт. Таблицы заменены встроенными, цепочка эффектов отличается."
    ]
    report = {}
    state = None
    try:
        if data.startswith(b"CcnK"):
            _legacy(data, out, warnings)
        elif data.startswith(b"XferJson\0"):
            state = _unpack(data)
            warnings = []
            report = _modern(state, out, warnings, library, cache)
        else:
            raise ValueError("нужен .fxp Serum или .SerumPreset")
    except (
        TypeError,
        AttributeError,
        IndexError,
        KeyError,
        OverflowError,
        zlib.error,
        struct.error,
        RecursionError,
    ) as fault:
        raise ValueError("некорректные параметры Serum") from fault
    active = {out.get(f"m{i}_dst") for i in range(1, 65) if out.get(f"m{i}_amt", 0) > 0}
    if not any(
        out.get(k + "_on") and (out.get(k + "_level") or dest in active)
        for k, dest in (("a", 5), ("b", 13), ("c", 42), ("sub", 17), ("noise", 18))
    ):
        raise ValueError("нет слышимого источника A/B/C, саба или шума после переноса")
    if state is not None:
        try:
            for key, dest, other in (("a", 5, "b"), ("b", 13, "a")):
                if (
                    out[key + "_on"]
                    and not out[key + "_level"]
                    and dest not in active
                    and any(
                        out[other + w] in (8, 9, 11, 14) for w in ("_warp", "_warp2")
                    )
                ):
                    out[key + "_route"] = 5
                    out[key + "_level"] = 1
            report.update(serum2.link(state, out, warnings, _plain, library, cache))
        except (
            TypeError,
            AttributeError,
            IndexError,
            KeyError,
            OverflowError,
            OSError,
        ) as fault:
            raise ValueError("Не удалось прочитать ресурсы Serum") from fault
    if cache:
        try:
            serum2.save_report(cache, {**report, "warnings": warnings})
        except OSError:
            warnings.append("Не удалось сохранить отчёт импорта.")
    return {"params": out, "warnings": warnings, **report}

if __name__ == "__main__":
    import argparse
    import sys

    parser = argparse.ArgumentParser()
    parser.add_argument("--library")
    parser.add_argument("--cache")
    args = parser.parse_args()
    try:
        result = convert(
            sys.stdin.buffer.read(MAX_FILE + 1), library=args.library, cache=args.cache
        )
        print(json.dumps(result, allow_nan=False))
    except ValueError as error:
        sys.exit(str(error))
