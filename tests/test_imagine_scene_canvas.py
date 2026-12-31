"""A portrait can guide an illustration without determining its aspect ratio."""

import sys
from contextlib import nullcontext
from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_imagine_prompt_handoff import studio as studio

from modules.studio.imagegen import reference
from modules.studio.imagegen.engine import Engine, Request
from modules.studio.imagegen.worker import _worker_request


def test_album_reference_keeps_scene_dimensions(studio, tmp_path, monkeypatch):
    image, _, _, renders = studio
    image.default_checkpoint = "Lake"
    monkeypatch.setattr(image, "_runtime_problem", lambda: "")
    monkeypatch.setattr(image, "_models_service", lambda: None)
    path = tmp_path / "portrait.png"
    path.touch()
    scene = {
        "prompt": "An explorer looking at a harbour",
        "width": 256,
        "height": 192,
        "anchor": "Iris",
        "who": "",
        "reference": str(path),
        "denoise": 0.68,
        "seed": 740,
    }
    image.draw_album(image._scope(), [scene], lambda: False, [])
    request = Request(**_worker_request(renders[0]))
    assert request.reference == str(path) and request.seed == 740
    engine = Engine("", tmp_path)
    monkeypatch.setattr(engine, "_load_comfy", lambda: (None,) * 4)
    monkeypatch.setitem(
        sys.modules, "torch", SimpleNamespace(inference_mode=nullcontext)
    )
    sizes = []

    class Pixels:
        def __getitem__(self, key):
            return self

        def detach(self):
            return self

        def clone(self):
            return self

        shape = (1, 16, 24, 32)

    def pixels(path, **kwargs):
        sizes.append(kwargs.get("canvas") or (192, 256))
        return Pixels()

    monkeypatch.setattr(reference, "load_image", pixels)
    monkeypatch.setattr(reference, "inpaint_inputs", lambda path, frame: ("mask", None))
    vae = SimpleNamespace(encode=lambda array: array)
    _, _, strength = engine._make_latent(None, request, vae)
    assert strength == 0.68
    assert sizes == [(256, 192)]
    engine._make_latent(None, Request("ordinary", reference=str(path)), vae)
    assert sizes[-1] == (192, 256)
    for changes in (
        {"edit": True},
        {"mask": "mask.png"},
        {"hold": "character"},
        {"moss_control": "depth"},
    ):
        engine._make_latent(None, replace(request, **changes), vae)
        assert sizes[-1] == (192, 256)
    legacy = _worker_request(request)
    legacy.pop("frame_canvas")
    assert not Request(**legacy).frame_canvas


@pytest.mark.parametrize(
    "size, canvas",
    [
        ((48, 64), (128, 64)),
        ((64, 48), (64, 128)),
        ((64, 48), (64, 48)),
        ((832, 1472), (1472, 832)),
    ],
)
def test_canvas_keeps_the_entire_subject(tmp_path, monkeypatch, size, canvas):
    np = pytest.importorskip("numpy")
    Image = pytest.importorskip("PIL.Image")
    ImageOps = pytest.importorskip("PIL.ImageOps")

    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(from_numpy=lambda x: x))
    src = tmp_path / "ref.png"
    im = Image.new("RGB", size, (20, 50, 100))
    im.paste((180, 35, 90), (0, 0, im.width, im.height // 5))
    im.paste((12, 180, 90), (0, im.height * 4 // 5, im.width, im.height))
    im.save(src)
    old = src.read_bytes()
    pixels = reference.load_image(str(src), canvas=canvas)
    assert pixels.shape == (1, canvas[1], canvas[0], 3)
    inside = ImageOps.contain(im, canvas, Image.Resampling.LANCZOS)
    x, y = (n - s for n, s in zip(canvas, inside.size, strict=True))
    cropped = pixels[0, y // 2 : y // 2 + inside.height, x // 2 : x // 2 + inside.width]
    np.testing.assert_array_equal(
        (cropped * 255).round().astype("uint8"), np.asarray(inside)
    )
    assert pixels.min() > 0 and pixels.max() <= 1
    assert src.read_bytes() == old
    assert reference.load_image(str(src)).shape == (1, size[1], size[0], 3)


def test_narrow_reference_and_canvas_limits(tmp_path, monkeypatch):
    np = pytest.importorskip("numpy")
    Image = pytest.importorskip("PIL.Image")

    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(from_numpy=lambda x: x))
    src = tmp_path / "strip.png"
    Image.new("RGB", (1, 1024), "white").save(src)
    pixels = reference.load_image(str(src), canvas=(128, 128))
    assert pixels.shape == (1, 128, 128, 3)
    assert np.all(pixels == 1)
    for invalid in [(0, 128), (128, reference.MAX_SOURCE_SIDE + 1)]:
        with pytest.raises(ValueError, match="canvas"):
            reference.load_image(str(src), canvas=invalid)


@pytest.mark.parametrize(
    "source, width, height, expected",
    [
        ("gm", 256, 192, True),
        ("gm", 0, 0, False),
        ("", 256, 192, False),
    ],
)
def test_only_sized_game_frames_request_fitting(
    studio, tmp_path, source, width, height, expected
):
    image, _, _, renders = studio
    image.default_checkpoint = "Lake"
    path = tmp_path / "portrait.png"
    path.touch()
    scene = "An explorer standing on a pier"
    image.take_frame(
        {
            "scope": image._scope(),
            "source": source,
            "prompt": scene,
            "width": width,
            "height": height,
        }
    )
    image.imagine_draw(scene, reference=str(path), denoise=0.68)
    assert renders[0].reference == str(path)
    assert renders[0].frame_canvas is expected
