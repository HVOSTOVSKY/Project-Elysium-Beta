"""Share the same custom Faust DSP instruments between Eliza and the owner."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
from collections import Counter
from pathlib import Path

from . import wavetables
from .vst import cached_render

DIR = Path(os.getenv("ELY_INSTRUMENTS") or Path(__file__).parent).expanduser()
_LOCK = threading.Lock()


class Instruments:
    def __init__(self, home: Path, rack=None):
        self.home = Path(home)
        self.rack = rack
        self.cache = self.home / "music" / "cache" / "faust"
        self.user_presets = self.home / "music" / "presets-ely"
        self.compiler = (self.home / "music" / "faustwasm" / "node_modules" / "@grame"
                         / "faustwasm" / "scripts" / "faust2wasm.js")
        self._meta: dict[str, dict] = {}


    def ids(self) -> list[str]:
        return sorted(p.stem for p in DIR.glob("*.dsp"))

    def source(self, iid: str) -> Path:
        path = DIR / f"{iid}.dsp"
        if not re.fullmatch(r"[a-z0-9_]{1,30}", iid or "") or not path.is_file():
            raise ValueError(f"нет инструмента «{iid}»; есть: {', '.join(self.ids())}")
        return path

    def find(self, name: str) -> str:

        low = (name or "").strip().lower()
        ids = self.ids()
        if low in ids:
            return low

        former = {
            "сирин": "sirin", "сильфида": "sylph", "удар": "udar", "пиксель": "pixel",
            "разлом": "razlom", "кислота": "kislota", "ансамбль": "ansambl",
        }
        if low in former:
            return former[low]
        for iid in ids:
            if low == self.meta(iid)["name"].lower():
                return iid
        for iid in ids:
            if low and low in self.meta(iid)["name"].lower():
                return iid
        raise ValueError(f"нет инструмента «{name}»; есть: "
                         + ", ".join(self.meta(i)["name"] for i in self.ids()))

    def ready(self) -> bool:
        return self.compiler.exists() and shutil.which("node") is not None

    def tables(self) -> Path:
        return wavetables.file(self.cache)


    def _key(self, iid: str) -> str:
        blob = self.source(iid).read_bytes() + (DIR / "ely.lib").read_bytes()
        return hashlib.sha1(blob + str(self.compiler).encode()).hexdigest()[:12]

    def build(self, iid: str) -> Path:

        out = self.cache / f"{iid}-{self._key(iid)}"
        if (out / "dsp-meta.json").exists():
            return out
        if not self.ready():
            raise ValueError("компилятор Faust не поставлен: нужен node и "
                             "$ELY_HOME/music/faustwasm (npm i @grame/faustwasm)")
        with _LOCK:
            if (out / "dsp-meta.json").exists():
                return out
            tmp = out.with_name(out.name + ".tmp")
            shutil.rmtree(tmp, ignore_errors=True)
            done = subprocess.run(["node", str(self.compiler), str(self.source(iid)), str(tmp),
                                   "-poly", "-no-template"],
                                  capture_output=True, text=True, timeout=300)
            if done.returncode != 0 or not (tmp / "dsp-meta.json").exists():
                raise ValueError(f"Faust не собрал {iid}: "
                                 + (done.stderr or done.stdout).strip()[-400:])
            for old in self.cache.glob(f"{iid}-*"):
                if old.is_dir() and old != tmp:
                    shutil.rmtree(old, ignore_errors=True)
            tmp.rename(out)
        return out

    def file(self, iid: str, name: str) -> Path | None:
        if name not in ("dsp-module.wasm", "dsp-meta.json", "effect-module.wasm",
                        "effect-meta.json", "mixer-module.wasm"):
            return None
        path = self.build(iid) / name
        return path if path.is_file() else None


    def meta(self, iid: str) -> dict:
        key = self._key(iid)
        got = self._meta.get(iid)
        if got and got["key"] == key:
            return got
        folder = self.build(iid)
        voice = json.loads((folder / "dsp-meta.json").read_text("utf-8"))
        params = _params(voice["ui"], "voice")
        effect = folder / "effect-meta.json"
        if effect.exists():
            params += _params(json.loads(effect.read_text("utf-8"))["ui"], "effect")
        params.sort(key=lambda p: (p["order"], p["id"]))
        top = {k: v for item in voice.get("meta") or [] for k, v in item.items()}
        info = {"key": key, "id": iid, "name": str(top.get("name") or iid),
                "kind": str(top.get("kind") or ""), "description": str(top.get("description") or ""),
                "params": params, "tables": "wt" in json.dumps(voice["ui"]) or _uses_tables(iid)}
        self._meta[iid] = info
        return info

    def catalog(self) -> list[dict]:
        out: list[dict] = []
        for iid in self.ids():
            try:
                m = self.meta(iid)
            except (ValueError, OSError, subprocess.SubprocessError) as fault:
                out.append({"id": iid, "name": iid, "error": str(fault)[:300]})
                continue
            out.append({**{k: v for k, v in m.items() if k != "key"},
                        "presets": sorted(self.presets(iid)), "build": m["key"]})
        return out

    def defaults(self, iid: str) -> dict:
        return {p["id"]: p["default"] for p in self.meta(iid)["params"]}

    def resolve(self, iid: str, key: str) -> dict:

        params = self.meta(iid)["params"]
        low = str(key).strip().lower()
        for p in params:
            if low == p["id"]:
                return p
        for p in params:
            if low == f"{p['group']} {p['name']}".lower():
                return p

        hits = [p for p in params if low == p["name"].lower()] or \
            [p for p in params if low and low in f"{p['group']} {p['name']}".lower()]
        if len(hits) == 1:
            return hits[0]
        if hits:
            raise ValueError(f"«{key}» подходит к нескольким: "
                             + ", ".join(f"{p['id']} ({p['group']}: {p['name']})" for p in hits[:8]))
        raise ValueError(f"у {self.meta(iid)['name']} нет параметра «{key}»")

    def value(self, param: dict, raw) -> float:

        if param.get("menu"):
            for value, label in param["menu"]:
                if str(raw).strip().lower() in (label.lower(), str(value)):
                    return float(value)
        try:
            number = float(str(raw).replace(",", "."))
        except ValueError:
            raise ValueError(f"{param['name']}: «{raw}» — не число"
                             + (f"; варианты: {', '.join(label for _v, label in param['menu'])}"
                                if param.get("menu") else "")) from None
        return max(param["min"], min(param["max"], number))

    def apply(self, iid: str, params: dict, pairs: dict) -> tuple[dict, list[str]]:
        params = dict(params or {})
        done = []
        for key, raw in (pairs or {}).items():
            p = self.resolve(iid, key)
            params[p["id"]] = self.value(p, raw)
            done.append(f"{p['group']}: {p['name']} = {_show(p, params[p['id']])}")
        return params, done

    def describe(self, iid: str, params: dict | None = None) -> str:
        m = self.meta(iid)
        values = {**self.defaults(iid), **(params or {})}
        lines = [f"{m['name']} — {m['kind']}. {m['description']}"]
        group = None
        for p in m["params"]:
            if p["group"] != group:
                group = p["group"]
                lines.append(f"\n[{group}]")
            span = (" / ".join(label for _v, label in p["menu"]) if p.get("menu")
                    else f"{_num(p['min'])}…{_num(p['max'])}{(' ' + p['unit']) if p['unit'] else ''}")
            lines.append(f"  {p['id']} «{p['name']}» = {_show(p, values.get(p['id']))}  ({span})")
        return "\n".join(lines)


    def presets(self, iid: str) -> dict[str, dict]:
        found: dict[str, dict] = {}
        factory = DIR / f"{iid}.presets.json"
        if factory.exists():
            found.update(json.loads(factory.read_text("utf-8")))
        found.update(self._user_bank(iid))
        return found

    def _user_bank(self, iid: str) -> dict[str, dict]:
        if iid not in self.ids():
            raise ValueError("Unknown instrument")
        found: dict[str, dict] = {}
        folder = self.user_presets / iid
        if folder.is_symlink():
            return found
        for path in sorted(folder.glob("*.json")):
            try:
                if path.is_symlink() or not path.is_file() or path.stat().st_size > 2_000_000:
                    continue
                params = json.loads(path.read_text("utf-8"))
                if isinstance(params, dict) and all(
                    type(value) in (int, float) and math.isfinite(value) for value in params.values()
                ):
                    found[path.stem] = params
            except (OSError, ValueError, OverflowError):
                continue
        return found

    def presets_text(self, iid: str, query: str = "") -> str:
        needle = query.strip().casefold()
        names = sorted(name for name in self.presets(iid) if needle in name.casefold())
        if not names:
            return f"По запросу «{query.strip()}» пресетов нет" if needle else "пресетов нет"
        limit = 40
        if not needle and len(names) > limit:
            groups = Counter(name.split(" · ", 1)[0] if " · " in name else "Без категории" for name in names)
            categories = ", ".join(f"{name} ({count})" for name, count in sorted(groups.items()))
            return f"Пресетов {len(names)}. Категории — {categories}. Передай категорию или часть названия в preset."
        result = ", ".join(names[:limit])
        if len(names) > limit:
            result += f"\nПоказаны {limit} из {len(names)}. Уточни запрос в preset."
        return result

    def preset(self, iid: str, name: str) -> tuple[str, dict]:
        all_ = self.presets(iid)
        low = (name or "").strip().lower()
        for key, params in all_.items():
            if key.lower() == low:
                return key, copy.deepcopy(params)
        hits = [k for k in all_ if low and low in k.lower()]
        if len(hits) == 1:
            return hits[0], copy.deepcopy(all_[hits[0]])
        if hits:
            raise ValueError(f"Название «{name}» неоднозначно. {self.presets_text(iid, name)}")
        raise ValueError(f"нет пресета «{name}» у {self.meta(iid)['name']}. {self.presets_text(iid)}")

    def save_preset(self, iid: str, name: str, params: dict) -> str:
        safe = re.sub(r"[^\w\- ]+", "", name or "").strip()[:40]
        if not safe:
            raise ValueError("пресету нужно имя")
        clean = {p["id"]: float(params[p["id"]]) for p in self.meta(iid)["params"]
                 if p["id"] in (params or {})}
        folder = self.user_presets / iid
        folder.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(clean, ensure_ascii=False, indent=1, allow_nan=False)
        with tempfile.NamedTemporaryFile(dir=folder, delete=False, mode="w", encoding="utf-8") as tmp:
            staged = Path(tmp.name)
            try:
                tmp.write(payload)
                tmp.close()
                staged.replace(folder / f"{safe}.json")
            finally:
                staged.unlink(missing_ok=True)
        return safe


    def render(self, piece, track, seconds_of) -> Path:

        if self.rack is None or not self.rack.ready():
            raise ValueError("нет окружения DawDreamer ($ELY_HOME/venvs/daw)")
        info = track.ely or {}
        iid = self.find(info.get("id") or "")
        params = {**self.defaults(iid), **(info.get("params") or {})}
        notes = [[n.pitch, n.vel, round(seconds_of(n.start), 4), round(seconds_of(n.dur), 4)]
                 for n in track.sorted()]
        seconds = max((s + d for _p, _v, s, d in notes), default=1.0) + 4.0
        key = hashlib.sha1(json.dumps([iid, self._key(iid), notes, params], sort_keys=True)
                           .encode()).hexdigest()[:20]
        out = self.rack.cache / f"{key}.wav"
        return cached_render(self.rack, out, lambda: {
            "op": "faust", "dsp": str(self.source(iid)), "lib": str(DIR),
            "tables": str(self.tables()) if self.meta(iid)["tables"] else "",
            "params": params, "notes": notes, "seconds": seconds,
        })


def _uses_tables(iid: str) -> bool:
    return "soundfile(" in (DIR / f"{iid}.dsp").read_text("utf-8")


def _params(ui: list, section: str) -> list[dict]:
    out: list[dict] = []

    def walk(items):
        for item in items:
            if "items" in item:
                walk(item["items"])
                continue
            if item.get("type") not in ("hslider", "vslider", "nentry", "checkbox"):
                continue
            meta = {k: v for m in item.get("meta") or [] for k, v in m.items()}
            if "hide" in meta:
                continue
            menu = []
            for part in str(meta.get("menu") or "").split(";"):
                if "=" in part:
                    value, label = part.split("=", 1)

                    menu.append([float(value) if re.fullmatch(r"-?\d+(\.\d+)?", value)
                                 else float(len(menu)), label])
            out.append({"id": item["label"], "name": str(meta.get("n") or item["label"]),
                        "group": str(meta.get("g") or ""), "order": int(meta.get("o") or 9999),
                        "unit": str(meta.get("u") or ""), "log": "log" in meta,
                        "min": float(item.get("min", 0)), "max": float(item.get("max", 1)),
                        "step": float(item.get("step", 0.001)),
                        "default": float(item.get("init", 0)), "menu": menu,
                        "section": section})
    walk(ui)
    return out


def _num(value: float) -> str:
    return f"{value:g}"


def _show(param: dict, value) -> str:
    if value is None:
        return "—"
    for v, label in param.get("menu") or []:
        if abs(v - float(value)) < 1e-6:
            return label
    unit = f" {param['unit']}" if param.get("unit") else ""
    return f"{float(value):.4g}{unit}"
