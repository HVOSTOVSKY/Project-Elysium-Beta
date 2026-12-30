"""Check the actual render request after preparation, without running a GPU."""

import json
import logging
from types import SimpleNamespace

import pytest

from ely.core.store import Store
from modules.studio.comfyui.plugin import ComfyPlugin
from modules.studio.imagegen.engine import Engine
from modules.studio.imagegen.plugin import ImagegenPlugin
from modules.studio.imagegen.registry import Entry


@pytest.fixture
def studio(tmp_path, monkeypatch):
    root = tmp_path / "models"
    root.mkdir()
    store = Store(tmp_path / "store.db")
    image = ImagegenPlugin()
    cfg = SimpleNamespace(
        paths=SimpleNamespace(home=tmp_path),
        locale="en",
        imagegen={"roots": [str(root)], "backend": "imagine"},
    )
    messages, renders = [], []

    def chat(request, **kwargs):
        messages.append(request)
        return SimpleNamespace(
            content=json.dumps(
                {
                    "subject": "A red fox sits to the left of a lamp. A blue cup is to its right.",
                    "negative": "noise",
                }
            )
        )

    ctx = SimpleNamespace(
        home=tmp_path,
        cfg=cfg,
        log=logging.getLogger("imagegen"),
        store=store,
        llm=SimpleNamespace(chat=chat),
    )
    image.setup(ctx)
    for name, kind, triggers in (
        ("Lake", "checkpoints", []),
        ("Brook", "checkpoints", []),
        ("Brush.st", "loras", ["ink_style"]),
        ("Print.st", "loras", ["pixel_style"]),
    ):
        path = root / name
        path.touch()
        image.registry.entries.append(
            Entry(
                str(path),
                name,
                kind,
                base="MOSS Image",
                steps=12,
                cfg=3,
                sha256=name,
                triggers=triggers,
                prompt_style="danbooru",
            )
        )

    def capture(request, engine):
        renders.append(request)
        return {"ok": False, "reason": "captured", "trace": []}

    monkeypatch.setattr(image, "draw_refusal", lambda *args: "")
    monkeypatch.setattr(image, "_llama_holds", lambda models: 0)
    monkeypatch.setattr(image, "_run_worker", capture)
    monkeypatch.setattr(Engine, "check", lambda *a, **kw: True)
    comfy = ComfyPlugin()
    comfy.ctx, comfy.log = ctx, ctx.log
    monkeypatch.setattr(comfy, "_imagegen", lambda: image)
    monkeypatch.setattr(comfy, "_draw_backend", lambda: "imagine")
    try:
        yield image, comfy, messages, renders
    finally:
        image.teardown()
        store.db.close()


@pytest.mark.parametrize("via_chat", [False, True])
def test_prepared_weights_reach_the_worker(studio, via_chat):
    image, comfy, calls, renders = studio
    report = image.image_prompting(
        "a fox and a lamp", "Lake", loras="Print.st:0.6, Brush.st:0.3"
    )
    assert "pixel_style" in report and "ink_style" in report
    assert "Print.st (0.6), Brush.st (0.3)" in calls[0][1]["content"]
    assert "Print.st" not in calls[0][0]["content"]
    result = comfy.imagine() if via_chat else image.imagine_draw()
    assert len(renders) == 1, result
    assert renders[0].model_path.endswith("Lake")
    assert renders[0].loras == [("Print.st", 0.6), ("Brush.st", 0.3)]
    assert list(renders[0].lora_files) == ["Print.st", "Brush.st"]


def test_failed_followup_does_not_reuse_last_scene(studio):
    image, _, _, renders = studio
    image.image_prompting("a fox", "Lake")
    assert image.prepared_prompt()[0]
    image.image_prompting("a lighthouse", "NoSuchModel")
    assert image.prepared_prompt() == ("", "")
    assert not image.prompting_done()
    image.imagine_draw()
    assert not renders


def test_checkpoint_prefix_refreshes_without_waiting_for_cache_expiry(studio):
    image, _, calls, _ = studio
    for entry in image.registry.entries:
        entry.base = "Anima"
    model = image.registry.entries[0]
    model.prompt_sample = "masterpiece, best quality, score_7, a sunset"
    image.image_prompting("a lamp", "Lake")
    first = image.prepared_prompt()[0]
    model.prompt_sample = "masterpiece, best quality, score_9, another example"
    image.image_prompting("a lamp", "Lake")
    second = image.prepared_prompt()[0]
    assert "score_7" in first and "score_9" in second and "score_7" not in second
    assert len(calls) == 2


def test_explicit_choices_and_new_chat_bundle_override_preparation(studio):
    image, comfy, _, renders = studio
    image.image_prompting("a lamp", "Lake", loras="Print.st:0.65")
    image.imagine_draw(loras="Brush.st:0.45")
    assert renders[-1].loras == [("Brush.st", 0.45)]
    image.imagine_draw(model="Brook")
    assert renders[-1].model_path.endswith("Brook") and not renders[-1].loras
    image._bundle_store().set("Lake", [{"name": "Brush.st", "weight": 0.25}])
    comfy.imagine()
    assert renders[-1].loras == [("Brush.st", 0.25)]
    image._bundle_store().set("Lake", [])
    comfy.imagine()
    assert not renders[-1].loras


def test_changed_menu_has_priority_over_old_model(studio):
    image, _, _, renders = studio
    image.image_prompting("a lamp", "Lake", loras="Print.st:0.6")
    image.store.set_user_setting("global", "draw_model", "Brook")
    image.imagine_draw()
    assert renders[-1].model_path.endswith("Brook") and not renders[-1].loras
    image.imagine_draw("a fresh scene")
    assert renders[-1].model_path.endswith("Brook") and not renders[-1].loras


@pytest.mark.parametrize("change", ["removed", "replaced", "triggers"])
def test_changed_assets_require_repreparation(studio, tmp_path, change):
    image, comfy, _, renders = studio
    image.image_prompting("a lamp", "Lake", loras="Print.st:0.6")
    layer = image.registry.entries[-1]
    if change == "removed":
        (tmp_path / "models/Print.st").unlink()
    elif change == "replaced":
        new = tmp_path / "replacement.st"
        new.touch()
        layer.path = str(new)
    else:
        layer.triggers = ["new_style"]
    result = comfy.imagine()
    assert "image_prompting" in result and not renders
    assert not image.prepared_prompt()[0]


def test_preparation_is_not_reused_after_a_game_frame(studio):
    image, _, _, renders = studio
    image.image_prompting("a lamp", "Lake", loras="Print.st:0.6")
    image.take_frame(
        {"scope": image._scope(), "prompt": "a lighthouse", "source": "gm"}
    )
    image.imagine_draw(model="Lake")
    assert renders and "lighthouse" in renders[-1].prompt
    assert not renders[-1].loras


@pytest.mark.parametrize("change", ["role", "session", "scope"])
def test_request_stays_with_the_conversation_and_role(studio, change):
    from ely.core import scope

    image, _, calls, renders = studio
    image.image_prompting("a lamp", "Lake", loras="Print.st:0.6")
    original = image.prepared_prompt()
    assert original[0]
    bind, reset, value = {
        "scope": (scope.set_scope, scope.reset_scope, "telegram:7"),
        "role": (scope.set_role, scope.reset_role, "guest"),
        "session": (scope.set_session, scope.reset_session, "new conversation"),
    }[change]
    token = bind(value)
    try:
        assert not image.prompting_done()
        assert image.prepared_prompt() == ("", "")
        image.imagine_draw()
        assert not renders
    finally:
        reset(token)
    assert image.prepared_prompt() == original
    assert len(calls) == 1


def test_no_implicit_default_override_after_explicit_preparation(studio):
    image, comfy, _, renders = studio
    image.default_checkpoint = "Brook"
    image.image_prompting("a lamp", "Lake", loras="Print.st:0.6")
    comfy.imagine()
    assert renders[-1].model_path.endswith("Lake")
    assert renders[-1].loras == [("Print.st", 0.6)]


def test_explicitly_empty_studio_selection_disables_automatic_loras(studio):
    image, _, _, renders = studio
    image.image_prompting("a lamp", "Lake", loras="Print.st:0.6")
    image._draw_in(image._scope(), "admin", model="Lake", loras="")
    assert renders and renders[-1].loras == []


def test_reference_lesson_supplies_real_image_parts_as_data(
    studio, monkeypatch, tmp_path
):
    import time

    from modules.studio.imagegen import art

    image, _, _, _ = studio
    image.registry.entries[0].model_id = 42
    caption = "A fox by a reading lamp, woodblock print"
    feed = {
        "items": [
            {
                "id": 3,
                "nsfwLevel": "None",
                "url": "https://example.invalid/original=true/a.jpeg",
                "meta": {"id": 3, "meta": {"prompt": caption, "steps": 8}},
            }
        ]
    }
    calls = []

    def fetch(url, dest):
        dest.write_bytes(b"source")
        return True

    def respond(messages, schema, **kw):
        calls.append(messages)
        if "score" in schema["properties"]:
            return {"score": 4, "note": "clean silhouette"}
        return {
            "technique": "Separate shapes with ink",
            "how": "Light the scene from behind",
            "example": caption,
            "when": "engraving",
            "adapt": "a heron, woodblock print",
        }

    output = tmp_path / "trial.png"
    output.write_bytes(b"result")
    monkeypatch.setattr(art.api, "get", lambda *args, **kw: feed)
    monkeypatch.setattr(art.api, "fetch_image", fetch)
    monkeypatch.setattr(image, "study_draw", lambda *args: str(output))
    image.ctx.llm.chat_json = respond
    lesson = art.study(image, draw=True, vision=True, deadline=time.monotonic() + 60)
    assert lesson["ok"] and lesson["saw"] and lesson["drew"]
    assert image.techniques.all()[0]["tries"][0]["score"] == 4
    assert len(calls) == 2
    for count, (system, user) in enumerate(calls, start=1):
        assert system["role"] == "system" and caption not in system["content"]
        assert user["role"] == "user"
        images = [
            part["image_url"]["url"]
            for part in user["content"]
            if part["type"] == "image_url"
        ]
        assert len(set(images)) == count
        assert all(url.startswith("data:image/") for url in images)


def test_moss_selection_order_and_prompt_cache(studio):
    image, _, calls, _ = studio
    bundle = image._bundle_store()
    bundle.set(
        "Lake",
        [{"name": "Print.st", "weight": 0.6}, {"name": "Brush.st", "weight": 0.3}],
    )
    for _ in range(2):
        image.image_prompting("a fox and a lamp")
    assert len(calls) == 1
    prompt = image.prepared_prompt()[0]
    assert prompt.index("pixel_style") < prompt.index("ink_style")
    assert "left of a lamp" in prompt and "cup is to its right" in prompt
    bundle.set("Lake", [{"name": "Brush.st", "weight": 0.8}])
    image.image_prompting("a fox and a lamp")
    assert len(calls) == 2 and "Brush.st (0.8)" in calls[-1][1]["content"]
    bundle.set("Lake", [])
    image.image_prompting("a fox and a lamp")
    assert len(calls) == 3
    assert all(
        tag not in image.prepared_prompt()[0] for tag in ("pixel_style", "ink_style")
    )
    for system, user in calls:
        assert system["role"] == "system" and user["role"] == "user"
        assert (
            "Brush.st" not in system["content"] and "umbrella" not in system["content"]
        )


@pytest.mark.parametrize(
    "sample,prefix",
    [
        (
            "masterpiece, best quality, score_9, score_8, score_7, year 2025",
            "masterpiece, best quality, score_9, score_8, score_7",
        ),
        (
            "masterpiece, best quality, hires, score_9, score_8, landscape",
            "masterpiece, best quality, hires, score_9, score_8",
        ),
        ("landscape, score_9", "masterpiece, best quality, score_7"),
    ],
)
def test_anima_quality_and_spatial_relations_survive_to_render(studio, sample, prefix):
    image, comfy, calls, renders = studio
    for entry in image.registry.entries:
        entry.base = "Anima"
    model = image.registry.entries[0]
    model.prompt_style, model.prompt_sample = "pony", sample
    image.image_prompting(
        "a fox and a lamp", "Lake", loras="Print.st:0.6, Brush.st:0.3"
    )
    assert sample not in calls[0][0]["content"]
    prepared = image.prepared_prompt()[0]
    assert prepared.startswith(prefix + ", pixel_style, ink_style, ")
    assert "left of a lamp" in prepared and "cup is to its right" in prepared
    assert "_up" not in prepared and "landscape" not in prepared
    comfy.imagine()
    assert renders[0].prompt == prepared


@pytest.mark.parametrize(
    "locale,ask",
    [
        ("en", "A lamp and a blue cup"),
        ("ru", "Лампа и синяя чашка"),
        ("ja", "ランプと青いカップ"),
        ("zh", "一盏灯和一个蓝色杯子"),
    ],
)
@pytest.mark.parametrize(
    "framing, camera, scene",
    [
        ("full_view", "Eye-level view.", "A red fox left of a blue cup."),
        (
            "requested_crop",
            "Extreme close-up of the handle.",
            "A blue cup with a white rim.",
        ),
        (
            "unspecified",
            "Side view.",
            "Two adults in front of a crowd in a busy square.",
        ),
    ],
)
def test_krea_direction_survives_to_render(
    studio, monkeypatch, locale, ask, framing, camera, scene
):
    image, comfy, calls, renders = studio
    image.ctx.cfg.locale = locale
    model = image.registry.entries[0]
    model.base, model.prompt_style, model.cfg = "Krea 2", "natural", 1.0
    example = "violet-magenta rim lighting"

    def chat(messages, **kwargs):
        calls.append(messages)
        return SimpleNamespace(
            content=json.dumps(
                {
                    "subject": scene,
                    "camera": camera,
                    "framing": framing,
                    "negative": "blur",
                }
            )
        )

    image.ctx.llm.chat = chat
    monkeypatch.setattr(image, "learned", lambda *args: example)
    image.image_prompting(ask, "Lake")
    system, user = calls[0]
    assert ask in user["content"] and example in user["content"]
    assert example not in system["content"] and "umbrella" not in system["content"]
    assert "clear space" in system["content"] and "Keep crowds" in system["content"]
    comfy.imagine()
    req = renders[0]
    assert not req.negative and example not in req.prompt
    assert req.prompt.index(camera) < req.prompt.index(scene)
    assert ("distant wide view" in req.prompt) == (framing == "full_view")
    assert ("empty space" in req.prompt) == (framing == "full_view")


@pytest.mark.parametrize("outcome", ["done", "error", "interrupted"])
def test_batch_does_not_consume_a_prepared_chat_request(studio, monkeypatch, outcome):
    import threading

    image, comfy, _, renders = studio
    scope = image._scope()
    image.image_prompting("a fox", "Lake", loras="Print.st:0.6")
    before = image.prepared_prompt(scope)
    assert before[0] and not image.last_frame(scope)
    monkeypatch.setattr(image, "_runtime_problem", lambda: "")
    monkeypatch.setattr(image, "_models_service", lambda: None)
    abort = threading.Event()
    seen = []

    def render(request, target):
        seen.append(
            (
                request.prepared_prompt(target),
                image.prepared_prompt(target),
                getattr(image, "_held_loan", None),
            )
        )
        if outcome == "error":
            raise OSError("render interrupted")
        if outcome == "interrupted":
            abort.set()
        return "файл: frame.png"

    frames = [{"prompt": "a boat", "negative": "haze"}, {"prompt": "a bridge"}]
    with monkeypatch.context() as rendering:
        rendering.setattr(ImagegenPlugin, "draw_on_button", render)
        if outcome == "error":
            with pytest.raises(OSError, match="render interrupted"):
                image.draw_frames(scope, frames, abort)
        else:
            left = image.draw_frames(scope, frames, abort)
            assert left == (frames[1:] if outcome == "interrupted" else [])
    expected = [("a boat", "haze")]
    if outcome == "done":
        expected.append(("a bridge", ""))
    assert [entry[0] for entry in seen] == expected
    assert all(entry[1:] == (before, None) for entry in seen)
    assert image.prepared_prompt(scope) == before and not image.last_frame(scope)
    comfy.imagine()
    assert len(renders) == 1 and renders[0].loras == [("Print.st", 0.6)]


@pytest.mark.parametrize("cancel", ["abort", "close", "reload", "active"])
def test_frame_delivery_checks_the_original_batch_before_sending(
    studio, monkeypatch, cancel
):
    import threading
    from unittest.mock import Mock

    image, _, _, _ = studio
    scope = image._scope()
    abort = threading.Event()
    context = image.ctx
    context.bus = Mock()
    context.bus.emit.return_value = {"delivered": 1}
    image.default_checkpoint = "Lake"
    monkeypatch.setattr(image, "_runtime_problem", lambda: "")
    monkeypatch.setattr(image, "_models_service", lambda: None)
    image._out().mkdir(parents=True, exist_ok=True)
    starts = []

    def render(request, engine):
        starts.append(request.prompt)
        if cancel == "abort":
            abort.set()
        elif cancel == "close":
            image._studio_stop.set()
        elif cancel == "reload":
            image.ctx = SimpleNamespace()
        path = image._out() / f"imagine-{len(starts)}.png"
        path.write_bytes(b"rendered")
        return {"ok": True, "path": str(path)}

    monkeypatch.setattr(image, "_run_worker", render)
    frames = [{"prompt": "a boat"}, {"prompt": "a bridge"}]
    done = []
    try:
        left = image.draw_frames(scope, frames, abort, done)
    finally:
        image._studio_stop.clear()
        image.ctx = context
    assert len(starts) == (2 if cancel == "active" else 1)
    sent = [c for c in context.bus.emit.call_args_list if c.args[0] == "media.ready"]
    assert len(sent) == len(done) == (2 if cancel == "active" else 0)
    assert left == ([] if cancel == "active" else frames)
    cold = ImagegenPlugin()
    cold.dir = image.dir
    assert len(list(image._out().glob("*.json"))) == len(starts)
    expected = str(image._out() / "imagine-2.png") if cancel == "active" else ""
    assert cold.last_drawn(scope) == expected


def test_album_render_is_not_a_chat_edit_target_after_restart(studio, monkeypatch):
    from pathlib import Path

    from ely.core.creative import local_art

    image, comfy, _, _ = studio
    scope = image._scope()
    image.default_checkpoint = "Lake"
    monkeypatch.setattr(image, "_runtime_problem", lambda: "")
    monkeypatch.setattr(image, "_models_service", lambda: None)
    root = image._out()
    root.mkdir(parents=True, exist_ok=True)
    chat = root / "imagine-1.png"
    chat.write_bytes(b"chat")
    chat.with_suffix(".json").write_text(json.dumps({"scope": scope, "path": str(chat)}))
    album = root / "imagine-2.png"

    def render(request, engine):
        assert local_art.get()
        album.write_bytes(b"album")
        return {"ok": True, "path": str(album)}

    monkeypatch.setattr(image, "_run_worker", render)
    done = []
    frame = {"prompt": "a boat in the harbor", "who": "Iris", "anchor": "Iris"}
    image.draw_album(scope, [frame], lambda: False, done)
    assert done == [(frame, str(album))]
    assert image._passport_of(album)["request"]["prompt"]
    cold = ImagegenPlugin()
    cold.dir = image.dir
    monkeypatch.setattr(comfy, "_imagegen", lambda: cold)
    assert Path(comfy._last_image()) == chat


@pytest.mark.parametrize("case", [
    "other_dialogues", "invalid_json_type", "missing_path", "different_picture",
    "directory", "broken_link", "redirected_image", "redirected_metadata",
])
def test_last_image_restores_only_its_own_intact_picture(studio, case):
    import os

    image, comfy, _, _ = studio
    scope = image._scope()
    root = image._out()
    root.mkdir(parents=True, exist_ok=True)

    def pair(n, owner):
        pic = root / f"imagine-{n}.png"
        pic.write_bytes(b"render")
        meta = pic.with_suffix(".json")
        meta.write_text(json.dumps({"scope": owner, "path": str(pic)}))
        os.utime(meta, (n, n))
        return pic, meta

    old, _ = pair(1, scope)
    if case == "other_dialogues":
        for i in range(2, 67):
            pair(i, "different")
    else:
        pic, meta = pair(2, scope)
        other = root.parent / "different.png"
        other.write_bytes(b"other")
        if case == "invalid_json_type":
            meta.write_text("[]")
        if case == "missing_path":
            meta.write_text(json.dumps({"scope": scope}))
        if case == "different_picture":
            meta.write_text(json.dumps({"scope": scope, "path": str(other)}))
        if case == "directory":
            pic.unlink()
            pic.mkdir()
        if case in ("broken_link", "redirected_image", "redirected_metadata"):
            try:
                if case == "redirected_image":
                    pic.unlink()
                    pic.symlink_to(other)
                else:
                    moved = meta.rename(root.parent / "different.json")
                    if case == "broken_link":
                        moved.unlink()
                    meta.symlink_to(moved)
            except OSError:
                pytest.skip("symlinks unavailable")
    assert comfy._last_image() == str(old)


def test_studio_rewrite_failure_preserves_edit_and_chat(studio):
    image, _, _, renders = studio
    original = "Red fox on a pier, foggy lake behind it."
    image.image_prompting("fox", "Lake")
    prior = image.prepared_prompt()
    calls = []

    def chat(messages, **opts):
        calls.append(messages)
        return SimpleNamespace(content='{"subject":"wide"}')

    image.ctx.llm.chat = chat
    params = {"action": "assist", "ask": "Make the water still", "model": "Lake", "prompt": original}
    result = image.imagine_api(params)
    assert "error" in result and "prompt" not in result
    assert len(calls) == 2 and "requested edit" in calls[0][0]["content"]
    assert original in calls[0][1]["content"] and params["prompt"] == original
    assert image.prepared_prompt() == prior and not renders


def test_studio_uses_selected_checkpoint_and_lora(studio):
    image, _, messages, renders = studio
    image._setting = lambda key, default="": "Brook" if key == "draw_model" else default
    response = image.imagine_api({"action": "assist", "model": "Lake", "ask": "A fox with a lamp",
                                      "loras": "Print.st:0.6", "negative": "grain"})
    assert "Lake" in response["notes"] and "pixel_style" in response["prompt"]
    assert "grain" in response["negative"]
    assert "focal point" in messages[0][0]["content"] and not renders
