"""A studio cover must never replace the next image in the conversation."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import time
from types import SimpleNamespace

import pytest
from test_imagine_prompt_handoff import studio as studio

from ely.core.creative import local_art


@pytest.fixture
def cover(studio, monkeypatch):
    image, comfy, _, renders = studio
    monkeypatch.delattr(comfy, "_imagegen")
    registry = SimpleNamespace(plugins={"imagegen": SimpleNamespace(instance=image)})
    monkeypatch.setattr(comfy, "app", SimpleNamespace(registry=registry), raising=False)
    monkeypatch.setattr(comfy, "_gate_refused", {}, raising=False)
    direction, generate = image.sketch_api()
    plan = direction("Wave", "dusk", "glass lighthouse on a cliff", 23, "")
    out = image.dir / "out"
    monkeypatch.setattr(comfy, "output_dir", out, raising=False)
    out.mkdir(exist_ok=True, parents=True)
    return image, comfy, renders, lambda ref=None: generate(image, comfy, plan, ref), out


def chat_state(image):
    return (
        image._prompted.copy(), image._prompted_negative.copy(),
        image._prompted_recipes.copy(), image._prompt_tried.copy(),
        image._frames.copy(), image._asked.copy(),
    )


@pytest.mark.parametrize("refine", [False, True])
@pytest.mark.parametrize("outcome", ["success", "failure", "empty_chat"])
def test_cover_and_chat_render_separate_requests(cover, monkeypatch, refine, outcome):
    image, comfy, renders, generate, out = cover
    if outcome != "empty_chat":
        image.image_prompting("light on a boat", "Lake", loras="Print.st:0.7")
        assert image.prompting_done()
    before = chat_state(image)
    ref = out / "prior.png" if refine else None
    if ref:
        ref.touch()
    result = out / "cover.png"

    def render(request, engine):
        assert local_art.get()
        renders.append(request)
        result.touch()
        return {"ok": True, "path": str(result)}

    with monkeypatch.context() as patch:
        if outcome == "failure":
            with pytest.raises(ValueError, match="captured"):
                generate(ref)
        else:
            patch.setattr(image, "_run_worker", render)
            assert generate(ref) == result
    assert not local_art.get() and comfy._imagegen() is image
    assert len(renders) == 1 and renders[0].seed == 23
    assert renders[0].reference == (str(ref) if ref else "")
    assert not renders[0].loras
    assert chat_state(image) == before
    if outcome != "empty_chat":
        comfy.imagine()
        assert len(renders) == 2
        assert renders[-1].model_path.endswith("Lake")
        assert renders[-1].loras == [("Print.st", 0.7)]


def test_new_chat_prompt_survives_a_concurrent_cover(cover, monkeypatch):
    image, comfy, renders, generate, _ = cover
    started, resume = Event(), Event()
    original = comfy.imagine
    image.image_prompting("a boat", "Lake", loras="Print.st:0.7")

    def wait_for_chat(**kwargs):
        started.set()
        assert resume.wait(8)
        return original(**kwargs)

    def job():
        with pytest.raises(ValueError, match="captured"):
            generate()
        assert comfy._imagegen() is image and not local_art.get()

    with ThreadPoolExecutor(max_workers=1) as pool:
        monkeypatch.setattr(comfy, "imagine", wait_for_chat)
        future = pool.submit(job)
        try:
            assert started.wait(8)
            assert comfy._imagegen() is image
            assert image._prompted[image._scope()][2] == "a boat"
            image.image_prompting("a new drawing", "Brook", loras="Brush.st:0.4")
            pending = chat_state(image)
        finally:
            resume.set()
        future.result(timeout=8)
    assert chat_state(image) == pending and not renders[0].loras
    original()
    assert len(renders) == 2 and renders[1].model_path.endswith("Brook")
    assert renders[1].loras == [("Brush.st", 0.4)]


def test_cover_obeys_the_original_drawing_permission(cover, monkeypatch):
    image, _, renders, generate, _ = cover
    monkeypatch.delattr(image, "draw_refusal")
    image._asked[image._scope()] = (time(), "What time is it?")
    with pytest.raises(ValueError, match="not asked"):
        generate()
    assert not renders and not local_art.get()


def test_comfy_exception_restores_registry_and_local_context(cover, monkeypatch):
    image, comfy, _, generate, _ = cover
    before = chat_state(image)

    def fail(**kwargs):
        assert comfy._imagegen() is not image
        assert comfy._prompting_ready()
        assert comfy._prompting_attempted(image._scope())
        raise OSError("interrupted")

    monkeypatch.setattr(comfy, "imagine", fail)
    with pytest.raises(OSError, match="interrupted"):
        generate()
    assert comfy._imagegen() is image and not local_art.get()
    assert chat_state(image) == before


def test_direct_comfy_workflow_keeps_chat_recipe(cover, monkeypatch):
    from threading import Lock

    image, comfy, renders, generate, out = cover
    image.image_prompting("a boat", "Lake", loras="Print.st:0.7")
    before = chat_state(image)
    second = type(comfy)()
    second.app = comfy.app
    destination = out / "workflow.png"

    def workflow(prompt, negative, seed, aspect, model, sampler, width, height, steps):
        art = comfy._imagegen()
        assert art is not image and second._imagegen() is image
        assert art._prompted[image._scope()][2].startswith("Square record sleeve")
        assert local_art.get() and (seed, width, height) == (23, 1024, 1024)
        destination.touch()
        return f"MEDIA:{destination}"

    monkeypatch.setattr(comfy, "_draw_backend", lambda: "comfy")
    monkeypatch.setattr(comfy, "_draw_lock", Lock(), raising=False)
    monkeypatch.setattr(comfy, "_imagine_locked", workflow)
    assert generate() == destination
    assert not renders and chat_state(image) == before
    assert comfy._imagegen() is image and not local_art.get()
