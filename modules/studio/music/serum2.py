"""Map local assets to Siren and transfer Serum 2 effects."""

import hashlib
import json
import math
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


def _store(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as fp:
        fp.write(data)
    Path(fp.name).replace(path)

def _resolve(root, folder, name, kind):
    name = name.replace("\\", "/").lstrip("/")
    if name.startswith("../Multisamples/") and folder == "Samples":
        folder, name = "Multisamples", name.removeprefix("../Multisamples/")
    elif folder in ("Tables", "Samples") and name.startswith("../Tables/"):
        folder = "Tables"
        name = name.removeprefix("../Tables/")
    elif kind == "Noise":
        for prefix, directory in [
            ("../Drum/", "Samples/Factory Non-Tonal/Drum"),
            ("../../Factory/", "Samples/Factory"),
            ("../../../Multisamples/", "Multisamples"),
        ]:
            if name.startswith(prefix):
                folder, name = directory, name.removeprefix(prefix)
                break
    parts = Path(name)
    allowed = {".sfz"} if kind == "MultiSample" else {".flac", ".wav", ".aiff", ".aif"}
    if (
        parts.is_absolute()
        or ".." in parts.parts
        or ":" in name
        or "\0" in name
        or parts.suffix.lower() not in allowed
    ):
        raise ValueError("Неверная ссылка на ресурс пресета")
    if not root:
        return None
    base = root / folder
    try:
        path = (base / parts).resolve()
        if not path.is_relative_to(base):
            raise ValueError("Ссылка ведёт за пределы библиотеки")
        if (
            not path.is_file()
            and kind == "MultiSample"
            and parts.parent == Path("Factory/Drums")
        ):
            matches = [
                base / parts.parent / sub / parts.name
                for sub in ("Acoustic", "Electronic")
            ]
            candidates = [x for x in matches if x.is_file()]
            if len(candidates) == 1:
                path = candidates[0].resolve()
        if not path.is_file() and path.parent.is_dir():
            matches = [
                x
                for x in path.parent.iterdir()
                if x.name.casefold() == parts.name.casefold()
            ]
            if len(matches) == 1:
                path = matches[0].resolve()
        if not path.is_relative_to(base):
            raise ValueError("Ссылка ведёт за пределы библиотеки")
        if path.is_file() and path.stat().st_size <= 128 << 20:
            return path.relative_to(root).as_posix()
    except (OSError, RuntimeError):
        return None
    return None

def _embedded_map(root, relative, sfz):
    """Preserve the patch's region layout and validate every region."""
    if not isinstance(sfz, str) or len(sfz) > 500_000 or "default_path" in sfz:
        return None
    folder = (root / relative.parent).resolve()
    if not folder.is_relative_to(root / "Multisamples") or not folder.is_dir():
        return None
    lines = []
    samples = 0
    for line in sfz.splitlines():
        if line.strip().startswith("//"):
            continue
        prefix, sep, ref = line.partition("sample=")
        if not sep:
            lines.append(line)
            continue
        samples += 1
        ref = Path(ref.strip().replace(chr(92), "/"))
        if (
            samples > 512
            or ref.is_absolute()
            or ref.suffix.lower() not in {".flac", ".wav", ".aif", ".aiff"}
        ):
            return None
        sample = (folder / ref).resolve()
        if not sample.is_relative_to(root):
            return None
        if not sample.is_file() and sample.parent.is_dir():
            matches = [
                x
                for x in sample.parent.iterdir()
                if x.name.casefold() == sample.name.casefold()
            ]
            if len(matches) == 1:
                ref = ref.with_name(matches[0].name)
                sample = matches[0].resolve()
        if not sample.is_relative_to(root) or not sample.is_file():
            return None
        lines.append(prefix + sep + ref.as_posix())
    return "\n".join(lines) if samples else None

def _source(typ, obj, params, plain):
    if typ == "WT":
        return "Tables", obj.get("relativePathToWT", ""), {}
    if typ == "Noise":
        return (
            "Samples/Factory Non-Tonal/Noises",
            obj.get("relativePathToNoiseSample", ""),
            {},
        )
    if typ == "MultiSample":
        return "Multisamples", obj.get("sfzPathRelative", ""), {}
    if typ not in ("Sample", "Granular", "Spectral"):
        raise ValueError("Неизвестный тип осциллятора")
    mode = {"kForward": 1, "kPingPong": 2}.get(params.get("LoopMode"), 3)
    v = plain(obj)
    return (
        "Samples",
        obj.get("samplePathRelative", ""),
        {
            "mode": 0 if typ == "Granular" else 5 if typ == "Spectral" else mode,
            "base": max(0, min(127, float(obj.get("baseNote", 60)))),
            "track": params.get("PitchTrack", 1) == 1,
            "density": max(0.5, min(200, v.get("Density", 30))),
            "length": max(0.005, min(1, v.get("GrainLength", 0.08))),
            "scan": max(
                -1,
                min(
                    1,
                    params.get("ScanRate", 100)
                    / 100
                    * obj.get("sampleRate", 48000)
                    / max(1, obj.get("numFrames", 48000)),
                ),
            ),
            "spread": max(0, min(1, v.get("RandomOffset", 0) / 100)),
        },
    )

def link(state, out, warnings, plain, library, cache):
    cache = Path(cache) if cache else None
    if cache and not library:
        library = os.getenv("ELYSIUM_SERUM_LIBRARY")
        saved = cache / "library.path"
        if not library and saved.is_file():
            library = saved.read_text(encoding="utf8")
    root = Path(library).expanduser().resolve() if library else None
    manifest = {}
    missing = []
    types = {}
    for i, key in enumerate(("a", "b", "c", "noise")):
        if not out.get(key + "_on"):
            continue
        osc = state[f"Oscillator{i}"]
        v = plain(osc)
        typ = "Noise" if i == 3 else v.get("Type", "WT").removeprefix("kOsc_")
        if typ == "Wavetable":
            typ = "WT"
        obj = osc.get(f"{typ}Osc{i}", {})
        folder, name, extra = _source(typ, obj, v, plain)
        types[key] = typ
        if key == "c":
            out["c_mode"] = extra.get("mode", 4 if typ == "MultiSample" else 6)
        if typ not in ("Noise", "WT"):
            out[key + "_pos"] = max(
                0, min(1, v.get("Position", v.get("Start", 0)) / 100)
            )
        samples = obj.get("embeddedWTData") if typ == "WT" else None
        if samples:
            if (
                not isinstance(samples, list)
                or len(samples) % 2048
                or len(samples) > 524288
                or not all(
                    type(x) in (int, float) and math.isfinite(x) and abs(x) < 100
                    for x in samples
                )
            ):
                raise ValueError("Некорректная встроенная таблица")
            manifest[key] = {"type": typ, "embedded": samples}
        elif not name and typ in ("WT", "Noise") and not obj.get("numFrames", 0):
            if typ == "WT" and "TablePos" not in plain(obj):
                out[key + "_pos"] = 2 / 3
            continue
        elif not name and typ == "Noise":
            out["noise_color"] = max(0, min(1, plain(obj).get("Color", 1)))
            continue
        else:
            path = _resolve(root, folder, name, typ) if name else None
            if name and root and typ == "MultiSample" and obj.get("embedded_sfz"):
                relative = Path(folder) / name.replace(chr(92), "/").lstrip("/")
                mapping = _embedded_map(root, relative, obj["embedded_sfz"])
                if mapping:
                    path = relative.as_posix()
                    extra["embedded_sfz"] = mapping
                elif path:
                    warnings.append(
                        f"{key.upper()} · использована внешняя раскладка SFZ."
                    )
            if not path:
                missing.append(f"{key.upper()} · {Path(name).name or typ}")
                continue
            manifest[key] = {"type": typ, "path": path, **extra}
    if missing:
        warnings.append("Нет ресурсов: " + ", ".join(missing))
        if cache:
            raise ValueError("Проверь папку Serum 2 Presets. " + warnings[-1])
    if manifest and cache:
        if root and any("path" in r for r in manifest.values()):
            manifest["root"] = str(root)
        payload = json.dumps(
            manifest, sort_keys=True, allow_nan=False, separators=(",", ":")
        ).encode()
        key = hashlib.sha256(payload).hexdigest()[:20]
        _store(cache / (key + ".json"), payload)
        location = cache / "library.path"
        if "root" in manifest and (
            not location.exists() or location.read_text(encoding="utf8") != str(root)
        ):
            _store(location, str(root).encode())
        for i in range(4):
            out[f"s2_id{i}"] = int(key[i * 5 : i * 5 + 5], 16)
        for name in ("a", "b", "c"):
            if name in manifest:
                out[name + "_linked"] = 1
    elif manifest:
        warnings.append("Без кэша переданы только параметры.")
    return {
        "sources": types,
        "missing": missing,
        "linked": sorted(set(manifest) - {"root"}) if cache else [],
    }

_EFFECTS = {
    "FXDelay": "dl",
    "FXReverb": "rv",
    "FXDistortion": "dist",
    "FXComp": "cmp",
    "FXChorus": "ch",
    "FXFlanger": "fl",
    "FXPhaser": "ph",
    "FXHyperD": "hyp",
    "FXFilter": "flt",
    "FXEQ": "eq",
    "FXBode": "fs",
    "FXUtils": "ut",
}

def filter_kind(value):
    code = str(value).lower()
    kinds = {
        "l6": 12,
        "l12": 0,
        "l18": 13,
        "l24": 1,
        "h6": 14,
        "h12": 2,
        "h18": 15,
        "h24": 3,
        "mgl6": 16,
        "mgl12": 17,
        "mgl18": 18,
        "mgl24": 7,
        "b12": 4,
        "b24": 4,
        "rm": 22,
        "combn": 9,
        "laddermg": 7,
        "dirtymg": 20,
    }
    if code in kinds:
        return kinds[code]
    return next(
        (
            kind
            for word, kind in (
                ("comb", 8),
                ("formant", 10),
                ("ladder", 7),
                ("notch", 5),
                ("band", 4),
                ("high", 2),
                ("hp", 2),
                ("diffuser", 11),
                ("phase", 21),
                ("24", 1),
            )
            if word in code
        ),
        0,
    )

def _rack(items, out, plain, limit):

    seen = set()
    slots = {}
    skipped = []
    partial = []
    for i, item in enumerate(items):
        key = next((k for k in item if k.startswith("FX")), "")
        tag = _EFFECTS.get(key)
        v = plain(item.get(key, {}))
        if v.get("Bypass") or item.get("bypassed") or v.get("Enable") == 0:
            continue
        if tag in ("flt", "rv") and tag in seen:
            tag += "2"
        if tag == "cmp" and v.get("Multiband"):
            tag = "ott"
        if tag == "rv2" and tag in seen:
            tag = "rv3"
        if not tag or tag in seen or i >= 80:
            skipped.append(key or f"FX #{i + 1}")
            continue
        seen.add(tag)
        slots[(key, i)] = tag
        prefix = f"fx_{tag}_"
        out[prefix + "order"] = i
        out[prefix + "on"] = 1
        if tag not in ("cmp", "ott", "eq", "ut"):
            out[prefix + "mix"] = limit(
                v.get("Wet", 100 if tag in ("dist", "flt", "flt2", "fs") else 30) / 100
            )
        handled = {"Bypass", "Wet", "Enable"}
        if tag == "dl" or tag.startswith("rv"):
            out[prefix + "dry"] = 1.0 - out[prefix + "mix"]
        if tag == "ut":
            out["fx_ut_width"] = limit(v.get("Width", 100) / 100, 0, 2)
            out["fx_ut_bal"] = limit(v.get("Balance", 0) / 100, -1, 1)
            out["fx_ut_mono"] = (
                limit(v.get("LFXover", 120), 20, 500) if v.get("LFMono") else 20
            )
            out["fx_ut_hp"] = limit(v.get("HPF", 20), 20, 2000)
            out["fx_ut_lp"] = limit(v.get("LPF", 20000), 1000, 20000)
            out["fx_ut_gain"] = limit(v.get("LevelOut", 0), -24, 24)
            handled.update(
                ("Width", "Balance", "LFMono", "LFXover", "HPF", "LPF", "LevelOut")
            )
        elif tag == "dist":
            out["fx_dist_drive"] = limit(v.get("Drive", 50) / 100)
            out["fx_dist_align"] = 1
            out["fx_dist_shape"] = {
                "kSoftClip": 1,
                "kHardClip": 2,
                "kDiode1": 3,
                "kDiode2": 3,
                "kSinFold": 4,
                "kLinFold": 5,
                "kTape": 12,
                "kAsym": 6,
            }.get(v.get("Mode"), 0)
            handled.update(("Drive", "Mode"))
        elif tag in ("rv", "rv2", "rv3"):
            out[prefix + "size"] = limit(v.get("Size", 50) / 100)
            out[prefix + "pre"] = limit(v.get("Delay", 10) / 1000, 0, 0.2)
            out[prefix + "decay"] = limit(v.get("Decay", v.get("Feedback", 32)) / 100)
            out[prefix + "width"] = limit(v.get("Width", 100) / 100)
            out[prefix + "type"] = {"kVintage": 2, "kRoom": 1, "kPlate": 2}.get(
                v.get("Type"), 0
            )
            handled.update(("Size", "Delay", "Decay", "Feedback", "Width", "Type"))
        elif tag == "dl":
            out["fx_dl_fb"] = limit(v.get("Feedback", 35) / 100, 0, 0.92)
            out["fx_dl_time"] = limit(v.get("TimeL", 0.5) / 2, 0.0625, 2)
            out["fx_dl_ping"] = int(v.get("Mode") == 1)
            if "Freq" in v:
                centre = limit(v["Freq"], 20, 20000)
                ratio = 2 ** limit(v.get("BW", 4) / 2, 0, 10)
                out["fx_dl_hp"] = limit(centre / ratio, 20, 2000)
                out["fx_dl_lp"] = limit(centre * ratio, 1000, 20000)
                handled.update(("Freq", "BW"))
                partial.append(f"Delay #{i+1}: полоса фильтра")
            if v.get("Mode") == 2:
                partial.append(f"Delay #{i+1}: стереорежим")
            if "BeatSync" not in v and "TimeL" in v:
                partial.append(f"Delay #{i+1}: шкала времени")
            for side in "lr":
                time = v.get("Time" + side.upper())
                if time is not None and (v.get("BeatSync") == 0 or ("BeatSync" not in v and 0 < time < 0.125)):
                    out["fx_dl_sec_" + side] = limit(time, 0, 2)
                    handled.add("Time" + side.upper())
            handled.update(("TimeL", "Feedback", "Mode"))
            if v.get("TimeR") == v.get("TimeL"):
                handled.add("TimeR")
        elif tag == "ott":
            out["fx_ott_depth"] = limit(v.get("Wet", 100) / 100)
            out["fx_ott_out"] = limit(v.get("Makeup", 0), -24, 12)
            partial.append(f"Comp #{i+1}: модель OTT")
            handled.update(("Multiband", "Makeup"))
        elif tag == "cmp":
            out["fx_cmp_th"] = limit(v.get("Thresh", -12), -60, 0)
            out["fx_cmp_ratio"] = limit(v.get("Ratio", 4), 1, 20)
            out["fx_cmp_att"] = limit(v.get("Attack", 5) / 1000, 0.0001, 0.2)
            out["fx_cmp_rel"] = limit(v.get("Release", 100) / 1000, 0.01, 1.5)
            out["fx_cmp_gain"] = limit(v.get("Makeup", 0), 0, 24)
            handled.add("Makeup")
            handled.update(("Thresh", "Ratio", "Attack", "Release"))
        elif tag == "eq":
            for n, b, lo, hi in [(1, "l", 30, 500), (2, "h", 2000, 18000)]:
                out[f"fx_eq_{b}g"] = limit(v.get(f"Gain{n}", 0), -18, 18)
                freq = v.get(f"Freq{n}")
                if freq is not None:
                    out[f"fx_eq_{b}f"] = limit(20 * 1000 ** limit(freq / 100), lo, hi)
                out[f"fx_eq_{b}mode"] = limit(v.get(f"Type{n}", 0), 0, 2)
                if f"Reso{n}" in v:
                    out[f"fx_eq_{b}q"] = 0.2 * 40 ** limit(v[f"Reso{n}"] / 100)
                    partial.append(f"EQ #{i + 1}: шкала Q{n}")
                handled.update((f"Freq{n}", f"Gain{n}", f"Type{n}", f"Reso{n}"))
        elif tag == "hyp" and v.get("DimEWet", 0) > 0:
            out.update(
                fx_dim_on=1,
                fx_dim_order=i,
                fx_dim_mix=limit(v["DimEWet"] / 100),
                fx_dim_size=limit(v.get("DimESize", 30) / 100),
            )
            handled.update(("DimEWet", "DimESize"))
        elif tag in ("flt", "flt2"):
            out[prefix + "cut"] = 20 * 1000 ** limit(v.get("Freq", 1))
            out[prefix + "res"] = limit(v.get("Reso", 10) / 100)
            code = str(v.get("Type", "MgL12"))
            pair = code.removesuffix("12")
            if pair in ("LH", "LB", "LP", "LN", "HB", "HP", "HN", "BP", "BN", "PP", "PN", "NN"):
                kinds = {"L": 0, "H": 2, "B": 4, "N": 5, "P": 6}
                out[prefix + "type"] = kinds[pair[0]]
                out[prefix + "second"] = 1 + kinds[pair[1]]
                out[prefix + "freq2"] = 20 * 1000 ** limit(v.get("Var", 50) / 100)
                slots[(key, i, "Var")] = 90 if tag == "flt" else 91
                handled.add("Var")
                partial.append(f"Фильтр #{i + 1}: параллельные {pair}, шкала частоты")
            else:
                out[prefix + "type"] = filter_kind(code)
            handled.update(("Freq", "Reso", "Type"))
        elif tag == "fs":
            out["fx_fs_shift"] = limit(v.get("Shift", 0), -1000, 1000)
            out["fx_fs_blur"] = limit(v.get("Blur", 0) / 100)
            handled.update(("Shift", "Blur"))
        elif tag in ("ch", "ph", "fl"):
            if "Rate" in v:
                lo, hi = {"fl": (0.02, 5), "ph": (0.02, 8), "ch": (0.05, 6)}[tag]
                out[prefix + "rate"] = limit(v["Rate"], lo, hi)
            if "Depth" in v:
                out[prefix + "depth"] = limit(v["Depth"] / 100)
            handled.update(("Rate", "Depth"))
        if tag == "hyp":
            if "Rate" in v:
                out["fx_hyp_rate"] = limit(v["Rate"], 0.05, 5)
                if out["fx_hyp_rate"] == v["Rate"]:
                    handled.add("Rate")
            out["fx_hyp_detune"] = limit(v.get("Detune", 40) / 100)
            out["fx_hyp_voices"] = limit(v.get("Unison", 4), 2, 7)
            handled.update(("Detune", "Unison"))
        if tag == "ch":
            if "Feedback" in v:
                out["fx_ch_fb"] = limit(v["Feedback"] / 100, -0.66, 0.66)
                if abs(v["Feedback"]) <= 66:
                    handled.add("Feedback")
            if "Delay2" in v:
                out["fx_ch_delay"] = limit(v["Delay2"], 0.1, 30)
                partial.append(f"Chorus #{i+1}: общая задержка")
                handled.add("Delay2")
        if tag in ("fl", "ph") and "Feedback" in v:
            out[prefix + "fb"] = limit(v["Feedback"] / 100, -0.95 if tag == "fl" else 0, 0.95)
            handled.add("Feedback")
        if tag in ("eq", "cmp", "ut"):
            handled.discard("Wet")
        if missed := sorted(set(v) - handled):
            partial.append(f"{key} #{i + 1}: " + ", ".join(missed))
    return sorted(seen), skipped, slots, partial

_BUS_TARGETS = (89, 63, 58, 59, 65, 66, 84, 67, 78, 62, 60, 57, 61, 87, 88, 82, 83, 79)

def save_report(cache, report):
    _store(Path(cache) / "last-import.json",
           json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False).encode())

def effects(state, out, plain, limit):
    fx, skipped, slots, partial = _rack(state.get("FXRack0", {}).get("FX", []), out, plain, limit)
    for rack in (1, 2):
        params = {}
        items = state.get(f"FXRack{rack}", {}).get("FX", [])
        names, lost, local, notes = _rack(items, params, plain, limit)
        bus = f"Bus {rack} · "
        fx.extend(bus + name for name in names)
        skipped.extend(bus + name for name in lost)
        partial.extend(bus + note for note in notes)
        for k, x in params.items():
            out[k.replace("fx_", f"fx{rack + 1}_", 1)] = x
        for (kind, ix, *suffix), tag in local.items():
            slots[kind, rack * 100 + ix, *suffix] = tag
        key = f"FXBus{rack}Level"
        gain = plain(state.get("Global0", {})).get(f"FXBus{rack}Vol", 1)
        if items or gain != 1:
            out[f"send{rack}_gain"] = limit(gain, 0, 2)
        for i in range(7):
            route = plain(state.get(f"RoutingSlot{i}", {}))
            if key in route:
                out[f"send{rack}_{i}"] = limit(route[key] / 100)
    return fx, skipped, slots, partial

def target(slots, kind, ix, param):
    if kind == "RoutingSlot":
        if 0 <= ix < 7 and param in ("FXBus1Level", "FXBus2Level"):
            return 92 + ix + (7 if param == "FXBus2Level" else 0)
        return 0
    dst = _fx_target(slots, kind, ix, param)
    if ix < 100:
        return dst
    if dst in _BUS_TARGETS and ix < 300:
        return 106 + (ix // 100 - 1) * len(_BUS_TARGETS) + _BUS_TARGETS.index(dst)
    return 0

def _fx_target(slots, kind, ix, param):
    if param == "Var":
        return slots.get((kind, ix, param), 0)
    tag = slots.get((kind, ix))
    return {
        "ott": {"Wet": 64},
        "hyp": {"Wet": 57},
        "dist": {"Drive": 58, "Wet": 59},
        "fl": {"Wet": 60},
        "ph": {"Wet": 61, "Freq": 68},
        "ch": {"Wet": 62},
        "dl": {"Wet": 63, "Feedback": 89},
        "flt": {"Freq": 65, "Reso": 66, "Wet": 84},
        "flt2": {"Freq": 75, "Reso": 76, "Wet": 77},
        "rv": {"Wet": 67},
        "rv2": {"Wet": 78},
        "fs": {"Shift": 71, "Wet": 72, "Blur": 80},
        "ut": {"Width": 79},
        "eq": {"Freq1": 82, "Freq2": 83, "Gain1": 87, "Gain2": 88},
    }.get(tag, {}).get(param, 0)

def paths(state, out, slots, plain, limit, partial):
    used = {src for i in range(64) for src in state.get(f"ModSlot{i}", {}).get("source", [])}
    free = [i for i in range(8) if 6 + i not in used and 39 + i not in used
            and not state.get(f"LFO{i}", {}).get("pathData")]
    for i in range(64):
        mod = state.get(f"ModSlot{i}", {})
        if mod.get("destModuleTypeString") == "LFO" and mod.get("destModuleID") in free:
            free.remove(mod["destModuleID"])
    axes = {}
    for i in range(8):
        lfo = state.get(f"LFO{i}", {})
        if plain(lfo).get("Type") != "Path":
            continue
        data = lfo.get("pathData", {})
        n = min(data.get("numPoints", 0), len(data.get("xVals", [])), len(data.get("yVals", [])))
        if not 2 <= n <= 16:
            partial.append(f"LFO {i + 1}: размер траектории")
            continue
        partial.append(f"LFO {i + 1}: траектория по двум кривым, приближённая скорость")
        for axis, key in enumerate(("xVals", "yVals")):
            if axis and (39 + i not in used or not free):
                continue
            dst = free.pop() if axis else i
            axes[i, axis] = dst
            prefix = f"l{dst + 1}_"
            for k in ("mode", "rate", "sync"):
                out[prefix + k] = out[f"l{i + 1}_{k}"]
            out[prefix + "shape"] = 18
            out[prefix + "n"] = n
            for j, value in enumerate(data[key][:n]):
                out[prefix + f"x{j + 1}"] = j / (n - 1)
                out[prefix + f"y{j + 1}"] = 1 - limit(value) if axis else limit(value)
                out[prefix + f"c{j + 1}"] = 0
            if axis:
                slots["axis", 39 + i] = 5 + dst
    for link in state.get("lfoPointModAssignments", []):
        bus, i, pt = (link.get(k, -1) for k in ("busID", "lfoID", "pointID"))
        axis = link.get("target")
        dst = axes.get((i, axis))
        if link.get("lfoType") == 0 and axis == 1 and 0 <= i < 8 and out.get(f"l{i+1}_shape") == 18:
            dst = i
        if dst is None or not 0 <= bus < 16 or not 0 <= pt < out[f"l{dst + 1}_n"]:
            continue
        if f"point{bus}_addr" in out:
            partial.append(f"LFO Point {bus + 1}: несколько назначений")
            continue
        out[f"point{bus}_addr"] = 1 + dst * 16 + pt
        slots["point", bus] = 142 + bus
