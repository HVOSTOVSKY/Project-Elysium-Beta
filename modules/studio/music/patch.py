"""Define Eliza Synth wavetables, filter, envelopes, LFO and effects."""
from __future__ import annotations

import copy
import json
import math
import re
from pathlib import Path

from ely.core.studio_store import atomic_write, write_guard

TABLES = {
    "basic": "синус → треугольник → пила → квадрат",
    "pwm": "квадрат с сужающимся импульсом",
    "harmonic": "гармоники прибавляются по одной (органно-тёплый → яркий)",
    "formant": "гласные «а → э → и → о → у» (поющий, вокальный)",
    "metal": "негармоничные обертоны (колокол, металл)",
    "supersaw": "пила, всё богаче к концу",
}
SHAPES = ("sine", "triangle", "saw", "square", "sh")
TARGETS = ("cutoff", "pitch", "wt1", "wt2", "amp", "pan", "res")
FILTERS = ("lp", "hp", "bp", "notch")

DEFAULT: dict = {
    "name": "Init",
    "osc1": {"on": True, "table": "basic", "pos": 0.66, "oct": 0, "semi": 0,
             "fine": 0.0, "level": 0.8, "unison": 1, "detune": 0.15, "spread": 0.6},
    "osc2": {"on": False, "table": "basic", "pos": 0.66, "oct": 0, "semi": 0,
             "fine": 0.0, "level": 0.5, "unison": 1, "detune": 0.15, "spread": 0.6},
    "sub": {"on": False, "shape": "sine", "level": 0.5},
    "noise": {"level": 0.0},
    "filter": {"on": True, "type": "lp", "cutoff": 8000.0, "res": 0.15,
               "drive": 0.0, "env": 0.0, "key": 0.3},
    "fenv": {"a": 0.005, "d": 0.3, "s": 0.0, "r": 0.3},
    "amp": {"a": 0.005, "d": 0.2, "s": 0.8, "r": 0.25},
    "lfo1": {"shape": "sine", "rate": 4.0, "sync": "", "depth": 0.0, "target": "cutoff"},
    "lfo2": {"shape": "triangle", "rate": 0.3, "sync": "", "depth": 0.0, "target": "pitch"},
    "fx": {"drive": 0.0, "chorus": 0.0, "delay": 0.0, "delay_time": 0.375,
           "delay_fb": 0.35, "reverb": 0.15},
    "glide": 0.0,
    "volume": 0.8,
}

RANGES = {
    "pos": (0.0, 1.0), "oct": (-3, 3), "semi": (-12, 12), "fine": (-1.0, 1.0),
    "level": (0.0, 1.0), "unison": (1, 8), "detune": (0.0, 1.0), "spread": (0.0, 1.0),
    "cutoff": (20.0, 20000.0), "res": (0.0, 0.95), "drive": (0.0, 1.0),
    "env": (-1.0, 1.0), "key": (0.0, 1.0),
    "a": (0.001, 8.0), "d": (0.001, 8.0), "s": (0.0, 1.0), "r": (0.001, 10.0),
    "rate": (0.01, 30.0), "depth": (0.0, 1.0),
    "chorus": (0.0, 1.0), "delay": (0.0, 1.0), "delay_time": (0.01, 2.0),
    "delay_fb": (0.0, 0.9), "reverb": (0.0, 1.0),
    "glide": (0.0, 2.0), "volume": (0.0, 1.0),
}
SYNCS = ("", "1/1", "1/2", "1/4", "1/8", "1/16", "1/4.", "1/8.", "1/8t")

def _p(**over) -> dict:
    """Build a preset from defaults and overrides such as osc1.pos=0.9."""
    patch = copy.deepcopy(DEFAULT)
    for key, value in over.items():
        section, _, field = key.partition("__")
        if field:
            patch[section][field] = value
        else:
            patch[section] = value
    return patch

FACTORY: dict[str, dict] = {
    "Супер-пила": _p(name="Супер-пила", osc1__table="supersaw", osc1__pos=0.8, osc1__unison=7,
                    osc1__detune=0.35, osc1__spread=0.9, filter__cutoff=6000, filter__res=0.1,
                    amp__a=0.01, amp__r=0.4, fx__chorus=0.2, fx__reverb=0.25),
    "Рис-бас": _p(name="Рис-бас", osc1__table="basic", osc1__pos=0.66, osc1__oct=-1, osc1__unison=2,
                 osc1__detune=0.1, osc2__on=True, osc2__pos=0.66, osc2__oct=-1, osc2__fine=0.12,
                 sub__on=True, sub__level=0.5, filter__cutoff=900, filter__res=0.3, filter__drive=0.4,
                 lfo1__rate=0.5, lfo1__sync="1/2", lfo1__depth=0.35, lfo1__target="cutoff",
                 amp__s=1.0, amp__r=0.1, fx__drive=0.25, fx__reverb=0.0),
    "Саб": _p(name="Саб", osc1__table="basic", osc1__pos=0.0, osc1__oct=-1, filter__on=False,
             amp__a=0.003, amp__s=1.0, amp__r=0.08, fx__reverb=0.0),
    "Пульк": _p(name="Пульк", osc1__table="basic", osc1__pos=0.5, osc2__on=True, osc2__table="pwm",
               osc2__pos=0.4, osc2__oct=1, osc2__level=0.3, filter__cutoff=600, filter__res=0.25,
               filter__env=0.7, fenv__d=0.18, fenv__s=0.0, amp__d=0.35, amp__s=0.0, amp__r=0.2,
               fx__delay=0.25, fx__reverb=0.2),
    "Пэд": _p(name="Пэд", osc1__table="harmonic", osc1__pos=0.45, osc1__unison=4, osc1__detune=0.2,
             osc2__on=True, osc2__table="formant", osc2__pos=0.3, osc2__level=0.35,
             filter__cutoff=2400, filter__res=0.1, amp__a=0.9, amp__d=1.0, amp__s=0.85, amp__r=1.8,
             lfo1__shape="sine", lfo1__rate=0.15, lfo1__depth=0.25, lfo1__target="wt1",
             fx__chorus=0.4, fx__reverb=0.55),
    "Струнник": _p(name="Струнник", osc1__table="supersaw", osc1__pos=0.5, osc1__unison=5,
                  osc1__detune=0.18, filter__cutoff=3200, filter__res=0.05, amp__a=0.25,
                  amp__s=0.9, amp__r=0.7, lfo2__depth=0.05, lfo2__rate=5.0, lfo2__target="pitch",
                  fx__chorus=0.3, fx__reverb=0.45),
    "Колокол": _p(name="Колокол", osc1__table="metal", osc1__pos=0.6, filter__cutoff=9000,
                 amp__a=0.002, amp__d=1.6, amp__s=0.0, amp__r=1.4, fx__delay=0.2, fx__reverb=0.4),
    "Медь": _p(name="Медь", osc1__table="basic", osc1__pos=0.66, osc1__unison=3, osc1__detune=0.08,
              filter__cutoff=900, filter__res=0.1, filter__env=0.55, fenv__a=0.06, fenv__d=0.4,
              fenv__s=0.4, amp__a=0.05, amp__s=0.85, fx__reverb=0.3),
    "Воббл": _p(name="Воббл", osc1__table="basic", osc1__pos=0.66, osc1__oct=-1, osc1__unison=3,
               osc1__detune=0.12, sub__on=True, filter__cutoff=300, filter__res=0.55,
               filter__drive=0.6, lfo1__shape="sine", lfo1__sync="1/8", lfo1__depth=0.8,
               lfo1__target="cutoff", amp__s=1.0, fx__drive=0.4, fx__reverb=0.05),
    "Арп": _p(name="Арп", osc1__table="pwm", osc1__pos=0.3, osc2__on=True, osc2__table="basic",
             osc2__pos=0.66, osc2__oct=1, osc2__level=0.25, filter__cutoff=1800, filter__env=0.5,
             fenv__d=0.12, amp__d=0.15, amp__s=0.2, amp__r=0.12, fx__delay=0.35, fx__reverb=0.2),
    "Орган": _p(name="Орган", osc1__table="harmonic", osc1__pos=0.35, filter__on=False,
               amp__a=0.008, amp__s=1.0, amp__r=0.08, lfo2__depth=0.03, lfo2__rate=6.5,
               lfo2__target="pitch", fx__chorus=0.35, fx__reverb=0.25),
    "Чиптюн": _p(name="Чиптюн", osc1__table="pwm", osc1__pos=0.0, filter__on=False,
                amp__a=0.002, amp__d=0.05, amp__s=0.7, amp__r=0.03, fx__reverb=0.05),
    "Эсид": _p(name="Эсид", osc1__table="basic", osc1__pos=0.66, filter__cutoff=350,
              filter__res=0.8, filter__env=0.85, filter__drive=0.5, fenv__d=0.22, fenv__s=0.05,
              amp__s=0.9, amp__r=0.06, glide=0.08, fx__delay=0.2, fx__drive=0.3, fx__reverb=0.0),
    "Электропиано": _p(name="Электропиано", osc1__table="harmonic", osc1__pos=0.15,
                      osc2__on=True, osc2__table="metal", osc2__pos=0.2, osc2__oct=2,
                      osc2__level=0.12, filter__cutoff=5000, amp__a=0.003, amp__d=1.2, amp__s=0.25,
                      amp__r=0.4, lfo1__shape="sine", lfo1__rate=4.5, lfo1__depth=0.15,
                      lfo1__target="amp", fx__chorus=0.25, fx__reverb=0.3),
    "Хор": _p(name="Хор", osc1__table="formant", osc1__pos=0.2, osc1__unison=5, osc1__detune=0.12,
             filter__cutoff=3000, amp__a=0.35, amp__s=0.9, amp__r=1.2, lfo1__shape="triangle",
             lfo1__rate=0.2, lfo1__depth=0.3, lfo1__target="wt1", fx__chorus=0.5, fx__reverb=0.6),
    "Ветер": _p(name="Ветер", osc1__on=False, noise__level=0.8, filter__type="bp", filter__cutoff=1200,
               filter__res=0.6, lfo1__shape="sine", lfo1__rate=0.12, lfo1__depth=0.7,
               lfo1__target="cutoff", amp__a=1.5, amp__s=1.0, amp__r=2.5, fx__reverb=0.7),
}

def clamp(patch: dict) -> dict:
    """Fill missing parameters with defaults and clamp each control to its range."""
    out = copy.deepcopy(DEFAULT)
    for section, value in (patch or {}).items():
        if isinstance(value, dict) and isinstance(out.get(section), dict):
            out[section].update({k: v for k, v in value.items() if k in out[section]})
        elif section in out and not isinstance(out[section], dict):
            out[section] = value
    for section in out.values():
        if not isinstance(section, dict):
            continue
        for key, value in section.items():
            if key in RANGES and isinstance(value, (int, float)) and not isinstance(value, bool):
                lo, hi = RANGES[key]
                section[key] = type(lo)(min(hi, max(lo, value)))
    for osc in ("osc1", "osc2"):
        if out[osc]["table"] not in TABLES:
            out[osc]["table"] = "basic"
    if out["filter"]["type"] not in FILTERS:
        out["filter"]["type"] = "lp"
    for lfo in ("lfo1", "lfo2"):
        if out[lfo]["shape"] not in SHAPES:
            out[lfo]["shape"] = "sine"
        if out[lfo]["target"] not in TARGETS:
            out[lfo]["target"] = "cutoff"
        if out[lfo]["sync"] not in SYNCS:
            out[lfo]["sync"] = ""
    for key in ("glide", "volume"):
        lo, hi = RANGES[key]
        out[key] = min(hi, max(lo, float(out[key])))
    out["name"] = str(out.get("name") or "Без имени")[:40]
    return out

def set_value(patch: dict, path: str, value) -> dict:
    """Return a clamped patch with a parameter such as filter.cutoff set to 1200."""
    section, _, field = path.strip().partition(".")
    patch = copy.deepcopy(patch)
    if field:
        if section not in DEFAULT or not isinstance(DEFAULT[section], dict) \
                or field not in DEFAULT[section]:
            raise ValueError(f"нет ручки «{path}». Есть: {', '.join(knobs())}")
        default = DEFAULT[section][field]
        patch.setdefault(section, {})[field] = _cast(default, value)
    else:
        if section not in DEFAULT or isinstance(DEFAULT[section], dict):
            raise ValueError(f"нет ручки «{path}»")
        patch[section] = _cast(DEFAULT[section], value)
    return clamp(patch)

def _cast(default, value):
    if isinstance(default, bool):
        return str(value).lower() in ("1", "true", "да", "on", "вкл")
    if isinstance(default, int):
        return int(round(float(value)))
    if isinstance(default, float):
        return float(value)
    return str(value)

def knobs() -> list[str]:
    return [f"{s}.{f}" if isinstance(v, dict) else s
            for s, v in DEFAULT.items() if s != "name"
            for f in (v if isinstance(v, dict) else [None])]

def describe(patch: dict) -> str:
    """Describe the current patch so Eliza can identify the controls she adjusts."""
    p = clamp(patch)
    parts = [f"«{p['name']}»"]
    for osc in ("osc1", "osc2"):
        o = p[osc]
        if o["on"]:
            parts.append(f"{osc}: {o['table']} поз {o['pos']:.2f}, окт {o['oct']:+d} "
                         f"полутон {o['semi']:+d}, гр {o['level']:.2f}"
                         + (f", унисон {o['unison']}×{o['detune']:.2f}" if o["unison"] > 1 else ""))
    if p["sub"]["on"]:
        parts.append(f"саб {p['sub']['shape']} {p['sub']['level']:.2f}")
    if p["noise"]["level"]:
        parts.append(f"шум {p['noise']['level']:.2f}")
    f = p["filter"]
    if f["on"]:
        parts.append(f"фильтр {f['type']} {f['cutoff']:.0f} Гц, рез {f['res']:.2f}"
                     + (f", огиб {f['env']:+.2f}" if f["env"] else "")
                     + (f", драйв {f['drive']:.2f}" if f["drive"] else ""))
    a = p["amp"]
    parts.append(f"ADSR {a['a']:.3f}/{a['d']:.2f}/{a['s']:.2f}/{a['r']:.2f}")
    for lfo in ("lfo1", "lfo2"):
        lf = p[lfo]
        if lf["depth"]:
            parts.append(f"{lfo} {lf['shape']} {lf['sync'] or str(lf['rate']) + ' Гц'} → "
                         f"{lf['target']} {lf['depth']:.2f}")
    fx = {k: v for k, v in p["fx"].items() if k in ("drive", "chorus", "delay", "reverb") and v}
    if fx:
        parts.append("эффекты: " + ", ".join(f"{k} {v:.2f}" for k, v in fx.items()))
    return "; ".join(parts)

class PresetShelf:
    """Combine built-in presets with user presets in $ELY_HOME/music/presets/*.json."""

    def __init__(self, home: Path):
        self.dir = Path(home) / "music" / "presets"

    def names(self) -> list[str]:
        own = sorted(p.stem for p in self.dir.glob("*.json") if p.is_file() and not p.is_symlink())
        factory = {n.casefold() for n in FACTORY}
        return [*FACTORY, *[n for n in own if n.casefold() not in factory]]

    def get(self, name: str) -> dict:
        low = (name or "").strip().casefold()
        names = self.names()
        exact = {n.casefold(): n for n in names}
        key = exact.get(low) or exact.get(_safe(name).casefold())
        if key is None:
            key = next((n for n in names if low and low in n.casefold()), None)
        if key is None:
            raise ValueError(f"нет пресета «{name}»; есть: {', '.join(names)}")
        return self._read(key)

    def catalog(self) -> tuple[dict[str, dict], dict[str, str]]:
        presets = {}
        errors = {}
        for key in self.names():
            try:
                presets[key] = self._read(key)
            except (OSError, ValueError, TypeError, OverflowError) as error:
                errors[key] = f"Не удалось загрузить пресет ({type(error).__name__})"
        return presets, errors

    def _read(self, key: str) -> dict:
        if key in FACTORY:
            return clamp(FACTORY[key])
        path = self.dir / f"{key}.json"
        if path.is_symlink():
            raise ValueError("Недопустимый путь пресета")
        value = json.loads(path.read_text("utf-8"))
        if not isinstance(value, dict):
            raise ValueError("Повреждён пресет")
        return clamp(value)

    def save(self, patch: dict) -> str:
        patch = clamp(patch)
        name = _safe(patch["name"])
        factory = {n.casefold() for n in FACTORY}
        with write_guard(self.dir):
            if name.casefold() in factory:
                existing = {n.casefold() for n in self.names()}
                index = 1
                while name.casefold() in existing:
                    index += 1
                    suffix = f" {index}"
                    name = _safe(patch["name"])[:40 - len(suffix)] + suffix
            patch["name"] = name
            atomic_write(self.dir / f"{name}.json",
                         json.dumps(patch, ensure_ascii=False, indent=1, allow_nan=False))
        return name

def _safe(name: str) -> str:
    return re.sub(r"[^\w -]+", "", str(name or "")).strip()[:40] or "preset"

def sync_seconds(sync: str, tempo: float) -> float:
    """Convert a subdivision such as 1/8. to seconds at the current tempo."""
    if not sync:
        return 0.0
    m = re.fullmatch(r"1/(\d+)([.t]?)", sync)
    if not m:
        return 0.0
    beats = 4.0 / int(m.group(1))
    if m.group(2) == ".":
        beats *= 1.5
    elif m.group(2) == "t":
        beats *= 2 / 3
    return beats * 60.0 / max(1.0, tempo)

def lfo_rate(lfo: dict, tempo: float) -> float:
    period = sync_seconds(lfo.get("sync", ""), tempo)
    return 1.0 / period if period else float(lfo.get("rate") or 1.0)

FRAMES = 8
HARMONICS = 64

def frame_harmonics(table: str, frame: int) -> list[float]:

    t = frame / (FRAMES - 1)
    out = []
    for k in range(1, HARMONICS + 1):
        if table == "basic":

            sine = 1.0 if k == 1 else 0.0
            tri = (8 / math.pi ** 2) / k ** 2 * (1 if k % 2 else 0) * (-1) ** ((k - 1) // 2)
            saw = 2 / math.pi / k
            sq = 4 / math.pi / k if k % 2 else 0.0
            if t < 1 / 3:
                u = t * 3
                a = sine * (1 - u) + tri * u
            elif t < 2 / 3:
                u = (t - 1 / 3) * 3
                a = tri * (1 - u) + saw * u
            else:
                u = (t - 2 / 3) * 3
                a = saw * (1 - u) + sq * u
        elif table == "pwm":
            width = 0.5 - 0.45 * t
            a = 2 / (math.pi * k) * math.sin(math.pi * k * width)
        elif table == "harmonic":
            count = 1 + t * 24
            a = (1.0 / k ** 0.7) * max(0.0, min(1.0, count - k + 1))
        elif table == "formant":
            vowels = [(800, 1150), (500, 1700), (300, 2300), (450, 800), (325, 700)]
            pos = t * (len(vowels) - 1)
            i = min(len(vowels) - 2, int(pos))
            u = pos - i
            f1 = vowels[i][0] * (1 - u) + vowels[i + 1][0] * u
            f2 = vowels[i][1] * (1 - u) + vowels[i + 1][1] * u
            freq = 110.0 * k
            a = (math.exp(-((freq - f1) / 120) ** 2) + 0.6 * math.exp(-((freq - f2) / 180) ** 2)
                 + 0.05 / k)
        elif table == "metal":

            a = (1.0 / k) * (1.0 if k in (1, 3, 5, 9, 13, 21, 34) else 0.15 * t)
            a *= 1 + t * (k in (9, 13, 21, 34))
        elif table == "supersaw":
            a = (2 / math.pi / k) * (1.0 if k <= 8 + t * 56 else 0.0)
        else:
            a = 1.0 if k == 1 else 0.0
        out.append(a)
    peak = max(abs(x) for x in out) or 1.0
    return [x / peak for x in out]
