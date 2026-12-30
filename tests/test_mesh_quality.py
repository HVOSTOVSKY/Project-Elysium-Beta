"""Stage controls, source silhouettes and output metrics with no model or GPU."""

import json

import pytest
from PIL import Image

from modules.studio.mesh3d import quality, studio


@pytest.mark.parametrize("engine", ["trellis", "pixal3d"])
def test_independent_steps(engine, tmp_path):
    path = tmp_path / "вид.png"
    Image.new("RGBA", (64, 64)).save(path)
    source = {"prompt": "fox"} if engine == "trellis" else {"views": {"front": path}}
    job = studio.options(
        dict(
            source, engine=engine, shape_steps=18, detail_steps=32, sharp=True, seed="0"
        )
    )
    spec = {"params": {"steps": 12, "cfg_strength": 3.5}}
    assert job["sharp"] and job["seed"] == 0
    assert quality.sampling(spec, job, False) == {"steps": 18, "cfg_strength": 3.5}
    assert quality.sampling(spec, job, True)["steps"] == 32
    assert quality.sampling(spec, {}, True)["steps"] == spec["params"]["steps"] == 12
    assert quality.sampling(spec, {"shape_steps": 24}, True)["steps"] == 12


@pytest.mark.parametrize("bad", [True, 0, 51, "12", 8.5, None])
def test_bad_steps(bad):
    with pytest.raises(ValueError):
        studio.options({"engine": "trellis", "prompt": "fox", "detail_steps": bad})


def test_sharp_is_explicit():
    with pytest.raises(ValueError):
        studio.options({"engine": "trellis", "prompt": "fox", "sharp": "no"})


def test_report(tmp_path, monkeypatch):
    np = pytest.importorskip("numpy")
    trimesh = pytest.importorskip("trimesh")
    monkeypatch.chdir(tmp_path)
    mask = np.zeros((60, 60), dtype="uint8")
    mask[10:50, 10:50] = 255
    assert not quality.silhouette(mask)["touches_edge"]
    mask[0, 0] = 255
    stats = quality.silhouette(mask)
    assert stats["touches_edge"] and 0.44 < stats["coverage"] < 0.45
    mesh = trimesh.creation.box()
    info = quality.geometry(mesh)
    assert info["faces"] == 12 and info["degenerate"] == 0
    quality.report({"seed": 17}, (12, 32), info, mesh, {"front": stats})
    report = json.loads((tmp_path / "quality.json").read_text())
    assert report["shape_steps"] == 12 and report["detail_steps"] == 32
    assert report["before"] == report["after"] == info
    assert report["views"]["front"] == stats
    mesh.vertices[1] = mesh.vertices[0]
    assert quality.geometry(mesh)["degenerate"] > 0
    mesh.vertices[1, 0] = np.nan
    with pytest.raises(ValueError):
        quality.geometry(mesh)
