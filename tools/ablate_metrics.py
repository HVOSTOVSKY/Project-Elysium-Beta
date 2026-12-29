"""Measure image differences, gradient, sharpness and range per seed."""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]
import numpy as np
from PIL import Image

from ely.paths import profile_home

HOME = profile_home() / "imagegen" / "ablations"


def load(path: str, size: tuple[int, int] | None = None) -> np.ndarray:
    with Image.open(path) as image:
        image = image.convert("RGB")
        if size and image.size != size:
            image = image.resize(size, Image.Resampling.LANCZOS)
        return np.asarray(image, dtype=np.float32) / 255.0


def luma(rgb: np.ndarray) -> np.ndarray:
    return rgb[..., 0] * 0.2126 + rgb[..., 1] * 0.7152 + rgb[..., 2] * 0.0722


def laplacian_var(y: np.ndarray) -> float:
    if y.ndim != 2 or min(y.shape) < 3:
        raise ValueError("Для лапласиана нужен кадр от 3 × 3")
    lap = y[1:-1, :-2] + y[1:-1, 2:] + y[:-2, 1:-1] + y[2:, 1:-1] - 4 * y[1:-1, 1:-1]
    return float(lap.var())


def gradient(y: np.ndarray) -> float:
    if y.ndim != 2 or min(y.shape) < 2:
        raise ValueError("Для градиента нужен кадр от 2 × 2")
    gx = np.abs(np.diff(y, axis=1)).mean()
    gy = np.abs(np.diff(y, axis=0)).mean()
    return float((gx + gy) / 2)


def spread(y: np.ndarray) -> float:
    lo, hi = np.percentile(y, [0.5, 99.5])
    return float(hi - lo)


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    from tools.ablate import run_folder

    folder = run_folder(HOME, sys.argv[1])
    plan = json.loads((folder / "plan.json").read_text(encoding="utf-8"))
    with (folder / "results.csv").open(encoding="utf-8", newline="") as fh:
        rows = {r["case"]: r for r in csv.DictReader(fh) if r["ok"] == "1"}
    bases = plan["bases"]
    anchor = plan.get("anchor") or "hc3"
    groups: dict[tuple[int, int], list[dict]] = {}
    for case in plan["cases"]:
        if case["case"] in rows:
            groups.setdefault((case["base"], case["seed"]), []).append(case)
    out = []
    for (bi, seed), cases in sorted(groups.items()):
        ref = next((c for c in cases if c["variant"] == "REF"), None) or next(
            (c for c in cases if c["variant"] == anchor), None
        )
        if ref is None:
            continue
        with Image.open(rows[ref["case"]]["path"]) as image:
            size = image.size
        ref_img = load(rows[ref["case"]]["path"])
        ref_y = luma(ref_img)
        ref_sharp, ref_grad = laplacian_var(ref_y), gradient(ref_y)
        exact = ref["variant"] == "REF"
        for case in cases:
            row = rows[case["case"]]
            img = load(row["path"], size)
            y = luma(img)
            out.append(
                {
                    "model": bases[bi]["label"].split(":")[0],
                    "base": bi,
                    "seed": seed,
                    "variant": case["variant"],
                    "seconds": float(row["seconds"] or 0),
                    "rmse_ref": (
                        float(np.sqrt(((img - ref_img) ** 2).mean()))
                        if exact
                        else float("nan")
                    ),
                    "sharp": laplacian_var(y) / max(ref_sharp, 1e-9),
                    "detail": gradient(y) / max(ref_grad, 1e-9),
                    "range": spread(y),
                    "defect": row["defect"] == "1",
                }
            )
    with (folder / "metrics.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(out[0]) if out else ["model"])
        writer.writeheader()
        writer.writerows(out)
    lines = [
        f"# Абляция {plan['name']}",
        "",
        "RMSE — до эталона (меньше — ближе к точному решению); резкость "
        "и детали — к эталону (1.00 = как у него); время — секунд на "
        "картинку с загрузкой модели.",
        "",
    ]
    for model in dict.fromkeys(r["model"] for r in out):
        mine = [r for r in out if r["model"] == model]
        lines += [
            f"## {model}",
            "",
            "| вариант | RMSE | резкость | детали | диапазон | время, с | n |",
            "|:--|--:|--:|--:|--:|--:|--:|",
        ]
        names = list(dict.fromkeys(r["variant"] for r in mine))

        def mean(values: list[float]) -> float:
            vals = [v for v in values if v == v]
            return sum(vals) / len(vals) if vals else float("nan")

        table = []
        for name in names:
            got = [r for r in mine if r["variant"] == name]
            table.append((mean([r["rmse_ref"] for r in got]), name, got))
        for rmse, name, got in sorted(table, key=lambda t: (t[0] != t[0], t[0])):
            lines.append(
                f"| {name}{' ⚠брак' if any(r['defect'] for r in got) else ''} | "
                + (f"{rmse:.4f}" if rmse == rmse else "—")
                + f" | {mean([r['sharp'] for r in got]):.2f}"
                f" | {mean([r['detail'] for r in got]):.2f}"
                f" | {mean([r['range'] for r in got]):.3f}"
                f" | {mean([r['seconds'] for r in got]):.0f} | {len(got)} |"
            )
        lines.append("")
    (folder / "summary.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
