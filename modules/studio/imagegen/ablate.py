"""Compare generation settings while holding the scene constant."""

from __future__ import annotations

import csv
import html
import itertools
import json
import random
import re
import time
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

KNOBS = ("sampler_engine", "quality", "character", "steps", "cfg", "sampler",
         "scheduler", "width", "height", "flow_shift", "telemetry")
NUMERIC = {"steps": int, "width": int, "height": int, "cfg": float,
           "flow_shift": float}

PRESETS: dict[str, dict[str, list[Any]]] = {
    "ddrk": {"sampler_engine": ["comfy", "ddrk"]},
    "quality": {"sampler_engine": ["ddrk"],
                "quality": ["fast", "balanced", "best"]},
    "character": {"sampler_engine": ["ddrk"],
                  "character": ["neutral", "sharp", "smooth"]},
    "full": {"sampler_engine": ["comfy", "ddrk"],
             "quality": ["fast", "balanced", "best"]},
}
CSV_FIELDS = ("case", "base", "seed", "variant", "model", "ok", "seconds",
              "peak_vram", "defect", "reason", "path")

@dataclass
class Base:

    label: str
    request: dict
    set: str = ""
    seeds: list[int] = field(default_factory=list)

@dataclass
class Case:
    case: str
    base: int
    seed: int
    variant: str
    request: dict

@dataclass
class Outcome:
    case: str
    base: int
    seed: int
    variant: str
    model: str
    ok: bool = False
    seconds: float = 0.0
    peak_vram: float = 0.0
    defect: bool = False
    reason: str = ""
    path: str = ""

@dataclass
class Plan:
    name: str
    bases: list[Base]
    seeds: list[int]
    grid: dict[str, list[Any]]
    notes: list[str] = field(default_factory=list)

    sets: dict[str, list[dict]] = field(default_factory=dict)

    anchor: str = ""

def flat_knobs(raw: dict) -> dict:
    """Flatten nested TOML keys such as ddrk.integrator."""
    out: dict[str, Any] = {}
    for key, value in raw.items():
        if isinstance(value, dict):
            for sub, inner in value.items():
                out[f"{key}.{sub}"] = inner
        else:
            out[key] = value
    return out

def apply_knobs(request: dict, knobs: dict) -> dict:

    out = dict(request)
    extra = dict(out.get("ddrk_extra") or {})
    for key, value in knobs.items():
        if key == "name":
            continue
        if key.startswith("ddrk."):
            extra[key[5:]] = value
        elif key == "steps_mul":
            out["steps"] = max(1, int(round(int(request.get("steps") or 20)
                                            * float(value))))
        else:
            out[key] = value
    if extra:
        out["ddrk_extra"] = extra
    return out

def parse_grid(pairs: Iterable[str]) -> dict[str, list[Any]]:
    """Parse comma-separated alternatives for each setting, retaining numeric types."""
    grid: dict[str, list[Any]] = {}
    for pair in pairs:
        key, _, raw = str(pair).partition("=")
        key = key.strip()
        if key not in KNOBS:
            raise ValueError(f"ручки «{key}» нет; есть: {', '.join(KNOBS)}")
        grid[key] = [_value(key, v) for v in raw.split(",") if v.strip()]
    return grid

def _value(key: str, raw: Any) -> Any:
    if key in NUMERIC:
        return NUMERIC[key](raw)
    if key == "telemetry":
        return str(raw).strip().lower() in ("1", "on", "true", "да")
    return str(raw).strip()

DDRK_ONLY = ("quality", "character")

def variants(grid: dict[str, list[Any]]) -> list[dict[str, Any]]:

    if not grid:
        return [{}]
    keys = list(grid)
    out: list[dict[str, Any]] = []
    for combo in itertools.product(*(grid[k] for k in keys)):
        knobs = dict(zip(keys, combo, strict=True))
        if knobs.get("sampler_engine") == "comfy":
            knobs = {k: v for k, v in knobs.items() if k not in DDRK_ONLY}
        if knobs not in out:
            out.append(knobs)
    return out

def variant_name(knobs: dict[str, Any]) -> str:
    if knobs.get("name"):
        return str(knobs["name"])
    return ", ".join(f"{k}={v}" for k, v in knobs.items()) or "как есть"

def cases(plan: Plan) -> list[Case]:
    """Group consecutive trials by model to reuse the disk cache."""
    out: list[Case] = []
    order = sorted(range(len(plan.bases)),
                   key=lambda i: str(plan.bases[i].request.get("model_path")))
    for bi in order:
        base = plan.bases[bi]
        combos = ([flat_knobs(v) for v in plan.sets[base.set]]
                  if base.set in plan.sets else variants(plan.grid))
        for seed in base.seeds or plan.seeds:
            for vi, knobs in enumerate(combos):
                request = apply_knobs(dict(base.request, seed=int(seed)), knobs)
                out.append(Case(case=f"b{bi}-s{seed}-v{vi}", base=bi,
                                seed=int(seed), variant=variant_name(knobs),
                                request=request))
    return out

def from_passport(path: str | Path) -> Base:
    """Read the baseline from the JSON file next to an earlier PNG."""
    data = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    request = dict(data.get("request") or data)
    request.pop("edit_latent", None)
    label = Path(str(request.get("model_path", ""))).stem or Path(path).stem
    return Base(label=f"{label}: {str(request.get('prompt', ''))[:60]}",
                request=request)

def from_recipe(recipe: Any, prompt: str, negative: str = "",
                size: tuple[int, int] | None = None) -> Base:
    """Build a baseline from a registry recipe and prompt."""
    from .choose import flow_shift_for
    width, height = size or tuple(recipe.size)
    missing = [t for t in recipe.triggers if t.lower() not in prompt.lower()]
    if missing:
        prompt = ", ".join([*missing, prompt])
    request = {"prompt": prompt, "negative": negative,
               "model_path": recipe.model_path, "base": recipe.base,
               "width": int(width), "height": int(height),
               "steps": int(recipe.steps or 0), "cfg": float(recipe.cfg or 0),
               "sampler": recipe.sampler, "scheduler": recipe.scheduler,
               "loras": [list(x) for x in recipe.loras],
               "flow_shift": flow_shift_for(recipe.base)}
    return Base(label=f"{recipe.model}: {prompt[:60]}", request=request)

def load_plan(path: str | Path, resolve: Callable[[str], Any] | None = None) -> Plan:

    raw_path = Path(path).expanduser()
    text = raw_path.read_text(encoding="utf-8")
    if raw_path.suffix == ".json":
        data = json.loads(text)
    else:
        import tomllib
        data = tomllib.loads(text)
    grid = dict(PRESETS.get(str(data.get("preset") or ""), {}))
    for key, values in (data.get("grid") or {}).items():
        if key not in KNOBS:
            raise ValueError(f"ручки «{key}» нет; есть: {', '.join(KNOBS)}")
        grid[key] = [_value(key, v) for v in values]
    bases: list[Base] = []
    notes: list[str] = []
    sets = {str(k): [dict(v) for v in vs]
            for k, vs in (data.get("sets") or {}).items()}
    for item in data.get("base") or []:
        if item.get("passport"):
            base = from_passport(item["passport"])
            base.set = str(item.get("set") or "")
            bases.append(base)
            continue
        if resolve is None:
            raise ValueError("база по имени модели, а реестра нет")
        recipe = resolve(str(item.get("model") or ""))
        if not getattr(recipe, "model_path", ""):
            notes.append(f"пропущена база «{item.get('model')}»: "
                         + "; ".join(getattr(recipe, "warnings", []) or []))
            continue
        size = item.get("size")
        base = from_recipe(recipe, str(item.get("prompt") or ""),
                           str(item.get("negative") or ""),
                           (int(size[0]), int(size[1])) if size else None)
        base.set = str(item.get("set") or "")
        base.seeds = [int(x) for x in item.get("seeds") or []]
        if item.get("label"):
            base.label = str(item["label"])
        for key in ("steps", "cfg", "sampler", "scheduler"):
            if key in item:
                base.request[key] = item[key]
        if base.set and base.set not in sets:
            raise ValueError(f"набора вариантов «{base.set}» в плане нет")
        bases.append(base)
    seeds = [int(s) for s in (data.get("seeds") or [1234])]
    name = re.sub(r"[^\w.-]+", "-", str(data.get("name") or raw_path.stem))
    return Plan(name=name, bases=bases, seeds=seeds, grid=grid, notes=notes,
                sets=sets, anchor=str(data.get("anchor") or ""))

def is_defect(answer: dict) -> bool:
    """Include variants the engine flagged as noisy or defective."""
    return "брак" in str(answer.get("reason") or "")

def outcome(case: Case, answer: dict) -> Outcome:
    return Outcome(case=case.case, base=case.base, seed=case.seed,
                   variant=case.variant,
                   model=Path(str(case.request.get("model_path", ""))).stem,
                   ok=bool(answer.get("ok")) and bool(answer.get("path")),
                   seconds=round(float(answer.get("seconds") or 0), 1),
                   peak_vram=float(answer.get("peak_vram") or 0),
                   defect=is_defect(answer),
                   reason=str(answer.get("reason") or "")[:300],
                   path=str(answer.get("path") or ""))

def read_results(folder: Path) -> dict[str, Outcome]:
    path = folder / "results.csv"
    if not path.exists():
        return {}
    out: dict[str, Outcome] = {}
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            out[row["case"]] = Outcome(
                case=row["case"], base=int(row["base"]), seed=int(row["seed"]),
                variant=row["variant"], model=row["model"],
                ok=row["ok"] == "1", seconds=float(row["seconds"] or 0),
                peak_vram=float(row["peak_vram"] or 0),
                defect=row["defect"] == "1", reason=row["reason"],
                path=row["path"])
    return out

def write_results(folder: Path, results: dict[str, Outcome]) -> None:
    path = folder / "results.csv"
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for item in results.values():
            row = asdict(item)
            row["ok"], row["defect"] = int(item.ok), int(item.defect)
            writer.writerow({k: row[k] for k in CSV_FIELDS})
    tmp.replace(path)

def save_plan(folder: Path, plan: Plan, all_cases: list[Case]) -> None:
    data = {"name": plan.name, "seeds": plan.seeds, "grid": plan.grid,
            "bases": [asdict(b) for b in plan.bases], "notes": plan.notes,
            "cases": [{"case": c.case, "base": c.base, "seed": c.seed,
                       "variant": c.variant} for c in all_cases],
            "at": time.strftime("%Y-%m-%d %H:%M:%S")}
    (folder / "plan.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=1, default=str),
        encoding="utf-8")

def run(plan: Plan, folder: Path, draw: Callable[[dict], dict],
        say: Callable[[str], None] = print, limit: int = 0,
        stop: Callable[[], bool] = lambda: False,
        skip: Callable[[Case], bool] = lambda _c: False) -> dict[str, Outcome]:

    folder.mkdir(parents=True, exist_ok=True)
    all_cases = cases(plan)
    save_plan(folder, plan, all_cases)
    results = read_results(folder)

    todo = [c for c in all_cases if not (c.case in results and results[c.case].ok)
            and not skip(c)]
    if limit:
        todo = todo[:limit]
    say(f"абляция «{plan.name}»: случаев {len(all_cases)}, "
        f"готово {len(all_cases) - len(todo)}, рисовать {len(todo)}")
    started = time.monotonic()
    for n, case in enumerate(todo, 1):
        if stop():
            say("остановлено по просьбе — готовое сохранено")
            break
        answer = draw(case.request)
        result = outcome(case, answer)
        if result.ok:
            src = Path(result.path)
            dst = folder / f"{case.case}{src.suffix or '.png'}"
            try:
                src.replace(dst)
                result.path = str(dst)

                dst.with_suffix(".json").write_text(json.dumps(
                    {"case": case.case, "variant": case.variant,
                     "request": case.request, "answer": answer},
                    ensure_ascii=False, indent=1, default=str),
                    encoding="utf-8")
            except OSError as error:
                say(f"{case.case}: картинка не переехала ({error}), "
                    f"оставлена на месте")
        results[case.case] = result
        write_results(folder, results)
        spent = time.monotonic() - started
        left = spent / n * (len(todo) - n)
        say(f"[{n}/{len(todo)}] {case.case} {case.variant}: "
            + (f"{result.seconds:.0f} с, пик {result.peak_vram:.1f} ГБ"
               + (" — БРАК" if result.defect else "")
               if result.ok else f"не вышло: {result.reason[:120]}")
            + f" · осталось ~{left / 60:.0f} мин")
    write_sheet(folder, plan, all_cases, results)
    write_pairs(folder, all_cases, results, anchor=plan.anchor)
    return results

SHEET_STYLE = """
:root{--bg:#f6f5f2;--fg:#1d1c1a;--muted:#6b6862;--card:#fff;--line:#dedbd5;
--bad:#b3261e}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){
--bg:#161514;--fg:#ecebe8;--muted:#a19d96;--card:#201f1d;--line:#34322f;
--bad:#f2b8b5}}
body{background:var(--bg);color:var(--fg);font:14px/1.4 system-ui,sans-serif;
margin:0;padding:16px}
h1{font-size:20px;margin:0 0 4px}p{color:var(--muted);margin:0 0 16px}
.wrap{overflow-x:auto}table{border-collapse:collapse}
th,td{border:1px solid var(--line);padding:6px;vertical-align:top;
background:var(--card)}th{font-weight:600;text-align:left;max-width:220px}
img{display:block;max-width:220px;height:auto}
.meta{color:var(--muted);font-size:12px;margin-top:4px}.bad{color:var(--bad)}
"""

def write_sheet(folder: Path, plan: Plan, all_cases: list[Case],
                results: dict[str, Outcome]) -> Path:
    """Arrange rows by baseline and seed with one column per variant."""
    names = list(dict.fromkeys(c.variant for c in all_cases))
    rows: dict[tuple[int, int], dict[str, Case]] = {}
    for case in all_cases:
        rows.setdefault((case.base, case.seed), {})[case.variant] = case
    esc = html.escape
    head = "".join(f"<th>{esc(n)}</th>" for n in names)
    body = []
    for (bi, seed), by_variant in rows.items():
        label = plan.bases[bi].label if bi < len(plan.bases) else f"база {bi}"
        cells = [f"<th>{esc(label)}<div class=meta>сид {seed}</div></th>"]
        for name in names:
            cell = by_variant.get(name)
            got = results.get(cell.case) if cell else None
            if not got:
                cells.append("<td class=meta>—</td>")
            elif not got.ok:
                cells.append(f"<td class='meta bad'>{esc(got.reason[:160])}</td>")
            else:
                mark = " <span class=bad>брак</span>" if got.defect else ""
                cells.append(
                    f"<td><a href='{esc(Path(got.path).name)}'><img "
                    f"loading=lazy src='{esc(Path(got.path).name)}' "
                    f"alt='{esc(got.case)}'></a><div class=meta>{got.seconds:.0f} с"
                    f" · {got.peak_vram:.1f} ГБ{mark}</div></td>")
        body.append("<tr>" + "".join(cells) + "</tr>")
    page = (f"<!doctype html><html lang=ru><head><meta charset=utf-8>"
            f"<meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>Абляция {esc(plan.name)}</title><style>{SHEET_STYLE}"
            f"</style></head><body><h1>{esc(plan.name)}</h1><p>"
            f"{esc(summary_line(all_cases, results))}</p><div class=wrap>"
            f"<table><tr><th></th>{head}</tr>{''.join(body)}</table></div>"
            f"</body></html>")
    path = folder / "index.html"
    path.write_text(page, encoding="utf-8")
    return path

def summary_line(all_cases: list[Case], results: dict[str, Outcome]) -> str:
    done = [results[c.case] for c in all_cases if c.case in results]
    ok = [r for r in done if r.ok]
    return (f"случаев {len(all_cases)}, нарисовано {len(ok)}, не вышло "
            f"{len(done) - len(ok)}, брак {sum(r.defect for r in ok)}")

def speed_table(results: dict[str, Outcome]) -> list[tuple[str, int, float, float]]:
    """Summarize image count, mean duration and mean peak memory by variant."""
    by: dict[str, list[Outcome]] = {}
    for item in results.values():
        if item.ok:
            by.setdefault(item.variant, []).append(item)
    return [(name, len(items), sum(i.seconds for i in items) / len(items),
             sum(i.peak_vram for i in items) / len(items))
            for name, items in sorted(by.items())]

def write_pairs(folder: Path, all_cases: list[Case],
                results: dict[str, Outcome], seed: int = 7,
                anchor: str = "") -> list[dict]:

    rng = random.Random(seed)
    groups: dict[tuple[int, int], list[Case]] = {}
    for case in all_cases:
        got = results.get(case.case)
        if got and got.ok and not got.defect:
            groups.setdefault((case.base, case.seed), []).append(case)
    pairs: list[dict] = []
    for (bi, seed_), group in sorted(groups.items()):
        for a, b in itertools.combinations(group, 2):
            if anchor and anchor not in (a.variant, b.variant):
                continue
            if "REF" in (a.variant, b.variant):
                continue
            left, right = (a, b) if rng.random() < 0.5 else (b, a)
            pairs.append({"id": f"{left.case}~{right.case}", "base": bi,
                          "seed": seed_, "left": left.case,
                          "right": right.case})
    rng.shuffle(pairs)
    (folder / "pairs.json").write_text(
        json.dumps(pairs, ensure_ascii=False, indent=1), encoding="utf-8")
    return pairs

def load_votes(folder: Path) -> dict[str, str]:
    path = folder / "votes.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}

def vote(folder: Path, pair_id: str, choice: str) -> None:
    """Record a left, right or tied vote, replacing any prior vote for this pair."""
    if choice not in ("left", "right", "tie"):
        raise ValueError(f"голос «{choice}» не понят")
    votes = load_votes(folder)
    votes[pair_id] = choice
    tmp = folder / "votes.tmp"
    tmp.write_text(json.dumps(votes, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    tmp.replace(folder / "votes.json")

def next_pair(folder: Path) -> dict | None:
    """Return the first pair awaiting a vote or None after all comparisons."""
    try:
        pairs = json.loads((folder / "pairs.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    votes = load_votes(folder)
    return next((p for p in pairs if p["id"] not in votes), None)

def tally(folder: Path) -> list[tuple[str, int, float]]:
    """Report comparisons and win rates by variant, counting a tie as half a win."""
    try:
        plan = json.loads((folder / "plan.json").read_text(encoding="utf-8"))
        pairs = json.loads((folder / "pairs.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    variant_of = {c["case"]: c["variant"] for c in plan.get("cases", [])}
    votes = load_votes(folder)
    games: dict[str, list[float]] = {}
    for pair in pairs:
        choice = votes.get(pair["id"])
        if not choice:
            continue
        left, right = variant_of[pair["left"]], variant_of[pair["right"]]
        score = {"left": 1.0, "right": 0.0, "tie": 0.5}[choice]
        games.setdefault(left, []).append(score)
        games.setdefault(right, []).append(1.0 - score)
    return sorted(((name, len(s), sum(s) / len(s)) for name, s in games.items()),
                  key=lambda row: -row[2])
