"""Imagine must preserve earlier outputs even if the next write fails."""

import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

from modules.studio.imagegen import worker
from modules.studio.imagegen.engine import Engine


def test_reusing_seed_after_999_images(tmp_path):
    engine = Engine("", "", tmp_path)
    engine.out_dir = tmp_path
    engine.say = lambda _: None
    name = "imagine-42.png"
    (tmp_path / name).touch()
    for number in range(2, 1000):
        (tmp_path / f"imagine-42-{number}.png").touch()
    assert engine._free_path(name) == tmp_path / "imagine-42-1000.png"


def test_dangling_link_is_not_a_free_filename(tmp_path):
    engine = Engine("", "", tmp_path)
    engine.out_dir = tmp_path
    try:
        (tmp_path / "imagine-1.png").symlink_to(tmp_path / "missing.png")
    except OSError:
        pytest.skip("Symbolic links unavailable")
    assert engine._free_path("imagine-1.png") == tmp_path / "imagine-1-2.png"


@dataclass
class _Request:
    prompt: str = "a cat"
    negative: str = "dog"
    steps: int = 4
    seed: int = 7


@pytest.mark.parametrize("case", ["normal", "metadata_failure", "silent_truncation", "bad_png", "missing"])
def test_real_worker_only_reports_readable_images(tmp_path, monkeypatch, case):
    image = pytest.importorskip("PIL.Image")
    plugin = tmp_path / "fake plugin"
    plugin.mkdir()
    png = tmp_path / "кадр.png"
    if case == "bad_png":
        png.write_bytes(b"not an image")
    elif case != "missing":
        image.new("RGB", (8, 8), "pink").save(png)
    original = png.read_bytes() if png.exists() else None
    libs = str(Path(image.__file__).resolve().parents[1])
    (plugin / "engine.py").write_text(f"""
import sys
from types import SimpleNamespace as Request
sys.path.insert(0, {libs!r})
sys.modules["torch"] = None
from PIL import PngImagePlugin
def fail(fp, *args, **kwargs):
    fp.write(b"truncated")
    if {case!r} == "metadata_failure":
        raise OSError("simulated disk full")
if {case!r} in ("metadata_failure", "silent_truncation"):
    PngImagePlugin.putchunk = fail
class Engine:
    def __init__(self, **kwargs):
        pass
    def generate(self, request):
        return Request(reason="", seconds=1, trace=[], path={str(png)!r})
""", encoding="utf-8")
    from modules.studio.imagegen import passport
    (plugin / "passport.py").write_bytes(Path(passport.__file__).read_bytes())
    monkeypatch.setattr(worker, "__file__", str(plugin / "worker.py"))
    root = str(tmp_path)
    result = worker._run_once(_Request(), root, root, root, root, lambda _: None, False)
    if case in ("missing", "bad_png"):
        assert result["ok"] is False and result["reason"], result
    else:
        assert result["ok"] is True and result["path"] == str(png), result
        if case in ("metadata_failure", "silent_truncation"):
            assert png.read_bytes() == original
            assert any("PNG" in line for line in result["trace"])
            if case == "metadata_failure":
                assert "simulated disk full" in str(result["trace"])
        with image.open(png) as loaded:
            loaded.load()
            if case == "normal":
                assert "a cat\nNegative prompt: dog\nSteps: 4" in loaded.text["parameters"]
    assert not list(tmp_path.glob(".imagine-*"))


@pytest.mark.parametrize("fail", [True, False])
def test_decode_cannot_overwrite_a_competing_writer(tmp_path, monkeypatch, fail):
    from contextlib import nullcontext
    from types import SimpleNamespace

    from modules.studio.imagegen import quality

    np = pytest.importorskip("numpy")
    image = pytest.importorskip("PIL.Image")
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(inference_mode=nullcontext))
    monkeypatch.setattr(quality, "looks_broken", lambda _: (False, "ok"))
    engine = Engine("", "", tmp_path)
    engine.out_dir = tmp_path
    engine.say = lambda _: None
    winner = tmp_path / "imagine-7.png"
    loser = tmp_path / "imagine-7-2.png"
    choose = engine._free_path

    def collide(name):
        target = choose(name)
        if target == winner:
            winner.write_bytes(b"first")
        return target

    monkeypatch.setattr(engine, "_free_path", collide)
    frame = SimpleNamespace(ndim=3, numpy=lambda: np.zeros((4, 4, 3)))
    vae = SimpleNamespace(decode=lambda _: SimpleNamespace(detach=lambda: SimpleNamespace(cpu=lambda: frame)))
    if fail:
        def partial(self, stream, **kwargs):
            stream.write(b"partial")
            raise OSError("disk full")

        monkeypatch.setattr(image.Image, "save", partial)
        with pytest.raises(OSError, match="disk full"):
            engine._decode(vae, None, winner.name)
        assert not loser.exists()
    else:
        assert engine._decode(vae, None, winner.name) == str(loser)
        with image.open(loser) as saved:
            saved.verify()
    assert winner.read_bytes() == b"first"
