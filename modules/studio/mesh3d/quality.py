"""Optional stage overrides and reproducible mesh measurements for local jobs."""

import json
from pathlib import Path


def controls(data):
    result = {}
    for key in ("shape_steps", "detail_steps"):
        if key in data:
            value = data[key]
            if type(value) is not int or not 8 <= value <= 50:
                raise ValueError(f"{key} must be an integer between 8 and 50")
            result[key] = value
    if type(data.get("sharp", False)) is not bool:
        raise ValueError("sharp must be a boolean")
    if data.get("sharp"):
        result["sharp"] = True
    return result


def sampling(spec, job, detail):
    params = dict(spec["params"])
    key = "detail_steps" if detail else "shape_steps"
    if key in job:
        params["steps"] = controls(job)[key]
    return params


def silhouette(alpha):
    import numpy as np

    mask = np.asarray(alpha) > 32
    edge = mask[[0, -1], :].any() or mask[:, [0, -1]].any()
    return {"coverage": round(float(mask.mean()), 5), "touches_edge": bool(edge)}


def geometry(mesh):
    import numpy as np

    xyz, faces = np.asarray(mesh.vertices), np.asarray(mesh.faces)
    if not len(xyz) or not len(faces) or not np.isfinite(xyz).all():
        raise ValueError("Empty or non-finite geometry")
    if faces.min() < 0 or faces.max() >= len(xyz):
        raise ValueError("Invalid face index")
    area = 0.0
    flat = 0
    for start in range(0, len(faces), 32768):
        a, b, c = xyz[faces[start : start + 32768]].transpose(1, 0, 2)
        twice = np.linalg.norm(np.cross(b - a, c - a), axis=1)
        area += float(twice.sum()) / 2
        flat += int(np.count_nonzero(twice == 0))
    return {
        "vertices": len(xyz),
        "faces": len(faces),
        "degenerate": flat,
        "extent": np.ptp(xyz, axis=0).tolist(),
        "area": area,
    }


def report(job, steps, before, mesh, masks=None):
    stats = {
        "engine": job.get("engine", "pixal3d"),
        "seed": job["seed"],
        "shape_steps": steps[0],
        "detail_steps": steps[1],
        "sharp": job.get("sharp", False),
        "before": before,
        "after": geometry(mesh),
        "views": masks or {},
    }
    Path("quality.json").write_text(json.dumps(stats, indent=2, allow_nan=False))
