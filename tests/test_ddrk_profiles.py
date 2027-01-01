"""Check profile selection and preservation of the effective settings."""
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from modules.studio.imagegen import ddrk  # noqa: E402
from modules.studio.imagegen.engine import Engine, Request  # noqa: E402


def test_checkpoint_profile(monkeypatch):
    engine = Engine("", "")
    engine._comfy = (None, Mock(), None, None)
    monkeypatch.setattr(engine, "_make_latent", lambda *a: ("latent", None, 1.0))
    st = {"steps": 16, "cfg": 3., "scheduler": "ddrk_beta12_arc", "integrator": "hc3"}
    node = Mock()
    node.sample_auto.return_value = ({"samples": Mock()}, "DDRK Arc")
    module = NS(_auto_settings=Mock(return_value=st), DDRKOmegaAutoNode=lambda: node)
    monkeypatch.setattr(ddrk, "_profile_module", lambda: module)
    baseline = Mock(return_value=(Mock(), "старый режим"))
    monkeypatch.setattr(ddrk, "sample", baseline)
    req = Request("tram", sampler_engine="ddrk", seed=80412)
    req.ddrk_profile = "detail"
    engine._sample("model", [], [], req)
    baseline.assert_not_called()
    node.sample_auto.assert_called_once()
    args = node.sample_auto.call_args.kwargs
    assert (args["quality"], args["model_type"], args["steps"], args["cfg"]) == (
        "best / Arc detail", "auto / checkpoint", 0, 0.)
    assert engine.applied.items() >= st.items()
    assert req.steps == 0 and req.cfg == 0
    req.steps, req.cfg, req.ddrk_profile = 19, 2.8, "balanced"
    engine._sample("model", [], [], req)
    args = node.sample_auto.call_args.kwargs
    assert (args["steps"], args["cfg"], args["quality"]) == (19, 2.8, "balanced")


def test_applied_fallback(monkeypatch):
    engine = Engine("", "")
    engine._comfy = (None, Mock(), None, None)
    monkeypatch.setattr(engine, "_make_latent", lambda *a: ("latent", None, 1.))
    monkeypatch.setattr(ddrk, "sample", lambda *a, **k: (None, "нет ноды"))
    req = Request("maker", sampler_engine="ddrk", sampler="euler", scheduler="normal")
    engine._sample(None, [], [], req)
    assert engine.applied["sampler_engine"] == "comfy"
    assert engine.applied["sampler"] == "euler"
    assert engine.applied["fallback"] == "нет ноды"
    assert (engine.applied["steps"], engine.applied["cfg"]) == (25, 7.)
    req.ddrk_profile = "detail"
    monkeypatch.setattr(ddrk, "_profile_module", lambda: None)
    with pytest.raises(RuntimeError, match="DDRK"):
        engine._sample(None, [], [], req)
    assert not engine.applied


def test_applied_passport(tmp_path):
    import json
    import sqlite3

    from modules.studio.imagegen.plugin import ImagegenPlugin

    db = sqlite3.connect(":memory:")
    obs = NS(ctx=NS(store=NS(db=db)), log=Mock(), _scope=lambda: "studio")
    req = Request("мастер", sampler="euler", sampler_engine="ddrk", seed=52193, ddrk_profile="detail")
    applied = {"width": 768, "height": 1024, "steps": 10, "cfg": 1., "sampler_engine": "ddrk",
                   "scheduler": "ddrk_model8_arc", "integrator": "hc3", "quality": "best / Arc detail"}
    answer = {"path": str(tmp_path/"image.png"), "applied": applied, "seconds": 30, "trace": []}
    ImagegenPlugin._passport(obs, req, NS(), answer)
    card = json.loads((tmp_path/"image.json").read_text())
    assert card["applied"] == applied
    assert card["request"]["steps"] == 0
    assert db.execute("SELECT engine, steps, cfg, width, quality FROM imagine_runs").fetchone() == (
        "ddrk", 10, 1., 768, "best / Arc detail")
    db.close()


def test_worker_png(tmp_path, monkeypatch):
    import json
    import sys

    from PIL import Image

    from modules.studio.imagegen.worker import WORKER_CODE

    png = tmp_path / "out.png"
    Image.new("RGB", (7, 5), "red").save(png, compress_level=0)
    before = png.read_bytes().split(b"IDAT", 1)[1]
    task = tmp_path / "task.json"
    out = tmp_path / "result.json"
    req = {"prompt": "трамвай", "sampler": "euler", "steps": 0, "cfg": 0, "width": 10, "height": 20}
    task.write_text(json.dumps({"request": req, "core_root": "", "plugin_root": str(tmp_path), "comfy_root": "", "models_root": "", "out_dir": ""}))
    applied = {"sampler_engine": "ddrk", "steps": 16, "cfg": 3., "scheduler": "ddrk_beta12_arc", "integrator": "hc3",
                   "width": 7, "height": 5}
    result = NS(reason="ok", path=str(png), seconds=4, trace=[], applied=applied)
    monkeypatch.setattr(Engine, "generate", lambda *_: result)
    monkeypatch.setattr(sys, "argv", ["worker", str(task), str(out)])
    monkeypatch.setattr(sys, "path", sys.path.copy())
    monkeypatch.setitem(sys.modules, "torch", NS(cuda=NS(is_available=lambda: False)))
    from modules.studio.imagegen import engine, passport
    monkeypatch.setitem(sys.modules, "_ely_imagegen.engine", engine)
    monkeypatch.setitem(sys.modules, "_ely_imagegen.passport", passport)
    monkeypatch.setitem(sys.modules, "_ely_imagegen", None)
    exec(WORKER_CODE, {})
    with Image.open(png) as img:
        assert "Steps: 16" in img.info["parameters"] and "Size: 7x5" in img.info["parameters"]
        assert "hc3" in img.info["parameters"] and "euler" not in img.info["parameters"]
        assert json.loads(img.info["elysium"])["applied"] == applied
        img.verify()
    assert png.read_bytes().split(b"IDAT", 1)[1] == before
    assert json.loads(out.read_text())["applied"] == applied


def test_studio_profiles(tmp_path, monkeypatch):
    from modules.studio.imagegen.studio import StudioMixin, creative
    studio = StudioMixin()
    studio._runtime_problem = lambda: ""
    studio._jobs = {}
    studio._draw_in = Mock(return_value=("", "dry"))
    monkeypatch.setattr(creative, "submit", lambda job, kind, scope, run, cancel: run())
    common = {"action": "draw", "prompt": "tram", "loras": "", "seed": 80412}
    studio.imagine_api(dict(common, ddrk_profile="detail"))
    assert studio._draw_in.call_args.kwargs["ddrk_profile"] == "detail"
    assert studio._draw_in.call_args.kwargs["loras"] == ""
    for extra in ({"ddrk_profile": "other"}, {"ddrk_profile": "detail", "loras": "x"},
                  {"ddrk_profile": "detail", "reference": "x"}, {"ddrk_profile": "balanced", "backend": "comfy"},
                  {"ddrk_profile": "detail", "hold": "x"}, {"ddrk_profile": "auto", "steps": -1},
                  {"ddrk_profile": "detail", "sampler": "euler"}, {"ddrk_profile": "detail", "edit": True}):
        assert "error" in studio.imagine_api(common | extra)
    assert studio._draw_in.call_count == 1
    picture = tmp_path / "src.png"
    picture.touch()
    studio.imagine_api(dict(common, reference=str(picture), mask=str(picture)))
    assert studio._draw_in.call_args.kwargs["mask"] == str(picture)
    for extra in ({"_scope": "guest"}, {"backend": "comfy"}, {"edit": True}):
        assert "error" in studio.imagine_api(dict(common, reference=str(picture), mask=str(picture), **extra))


def test_request_reaches_worker(tmp_path, monkeypatch):
    from modules.studio.imagegen.plugin import ImagegenPlugin
    from modules.studio.imagegen.registry import Entry, Registry
    from modules.studio.imagegen.studio import STUDIO_SCOPE

    plugin = ImagegenPlugin()
    path = tmp_path / "CottonMoss_test_turbo.safetensors"
    path.touch()
    plugin.dir = tmp_path
    plugin._runtime_problem = lambda: ""
    plugin.ctx = NS(home=tmp_path, bus=Mock(), store=Mock())
    plugin.ctx.bus.emit.return_value = {}
    plugin.log = Mock()
    plugin.registry = Registry(tmp_path / "empty.json")
    plugin.registry.entries = [Entry(path=str(path), name=path.name, kind="diffusion_models",
        title="CottonMoss", base="MOSS Image", steps=12, cfg=3.)]
    for key, value in {"draw_refusal": "", "frame_for": None, "own_frame": None, "_allow_nsfw": True,
                           "asked_text": "", "_models_service": None, "_llama_holds": 0., "_engine": Mock(),
                           "_setting": "balanced", "prepared_prompt": ("", "")}.items():
        monkeypatch.setattr(plugin, key, Mock(return_value=value))
    plugin._run_worker = Mock(return_value={"ok": False, "reason": "mock"})
    kw = {"model": path.name, "loras": "", "prompt": "tram", "seed": 80412}
    def attempt(**overrides):
        plugin._draw_in(STUDIO_SCOPE, "admin", **(kw | overrides))
        return plugin._run_worker.call_args.args[0]
    assert attempt().steps == 12
    # An existing catalogue may predate the addition of paired Auto evidence.
    import json
    from dataclasses import asdict

    from modules.studio.imagegen.scan import _version

    red = tmp_path / "RedCraft-REDMOSSv6-fp8-ComfyMCP.safetensors"
    red.touch()
    catalogue = plugin.registry
    entry = Entry(path=str(red), name=red.name, kind="checkpoints", base="MOSS Image",
                  version="REDMOSS6 Turbo", sha256="a"*64, steps=5, cfg=2., samples=10)
    catalogue.entries.append(entry)
    cache = tmp_path / "raw/files.jsonl"
    cache.parent.mkdir(exist_ok=True)
    pairs = [(8, 1), (5, 2), (8, 1)] + [(5, 2)] * 7
    record = {"path": str(red), "version": _version(red), "sha256": entry.sha256, "kind": entry.kind,
                  "civitai": {"name": entry.version, "images": [
                      {"url": str(i), "meta": {"steps": n, "cfgScale": c}} for i, (n, c) in enumerate(pairs)]}}
    cache.write_text(json.dumps(record) + "\n")
    auto = attempt(ddrk_profile="auto", model=red.name)
    hint = asdict(auto).get("auto_hint", {})
    assert (hint.get("steps"), hint.get("cfg"), hint.get("support"), hint.get("turbo")) == (5, 2., 8, True)
    assert (auto.steps, auto.cfg) == (0, 0.)
    assert not attempt(ddrk_profile="auto").auto_hint.get("steps")
    red.write_bytes(b"replacement")
    assert not attempt(ddrk_profile="auto", model=red.name).auto_hint.get("steps")
    catalogue.entries.pop()

    req = attempt(ddrk_profile="detail")
    assert (req.steps, req.cfg, req.sampler_engine, req.ddrk_profile) == (0, 0., "ddrk", "detail")
    assert not req.loras and not req.style_refs
    manual = attempt(ddrk_profile="balanced", steps=15, cfg=2.5)
    assert (manual.steps, manual.cfg) == (15, 2.5)
    assert manual.cache_text
    assert not attempt(ddrk_profile="balanced", cfg=1., negative="blur").negative
    assert "blur" in attempt(ddrk_profile="balanced", cfg=3., negative="blur").negative
    previous = plugin._run_worker.call_count
    _, reason = plugin._draw_in(STUDIO_SCOPE, "admin", ddrk_profile="detail", steps=8, **kw)
    assert "12" in reason and plugin._run_worker.call_count == previous
    pic = tmp_path / "result.png"
    pic.touch()
    models = Mock(current="original")
    models.alive.return_value = False
    models.model_start.return_value = "ОШИБКА: перезапуск"
    plugin._models_service.return_value = models
    plugin._run_worker.return_value = {"ok": True, "path": str(pic), "applied": {
        "sampler_engine": "ddrk", "steps": 16, "cfg": 3., "width": 768, "height": 1024,
        "scheduler": "ddrk_beta12_arc", "integrator": "hc3", "quality": "best / Arc detail"}}
    saved, said = plugin._draw_in(STUDIO_SCOPE, "admin", ddrk_profile="detail", **kw)
    assert saved == str(pic)
    assert "16 шагов" in said and "ddrk_beta12_arc" in said and "12 шагов" not in said
    assert "перезапуск" in said


def test_gallery_page(tmp_path):
    from pathlib import Path

    from modules.studio.imagegen.studio import StudioMixin

    studio = StudioMixin()
    studio._runtime_problem = lambda: ""
    studio.dir = tmp_path
    studio._comfy_out = lambda: None
    root = tmp_path / "out"
    root.mkdir()
    for i in range(12):
        (root/f"{i}.png").touch()
    studio._passport_of = Mock(side_effect=lambda p: {"scope": "guest" if int(p.stem) % 2 else "other"})
    row = studio._api_gallery({"offset": 3, "limit": 2})
    assert row["total"] == 12 and len(row["images"]) == 2
    assert studio._passport_of.call_count == 2
    guest = studio._api_gallery({"_scope": "guest", "offset": 1, "limit": 2})
    assert guest["total"] == 6 and len(guest["images"]) == 2
    assert all(int(Path(pic["path"]).stem) % 2 for pic in guest["images"])
    assert studio._api_gallery({"by": "студия"})["total"] == 0


def test_reuse_encoded_text(tmp_path, monkeypatch):
    import sys
    import time

    torch = pytest.importorskip("torch")
    pytest.importorskip("safetensors")

    from modules.studio.imagegen import engine as mod

    model = tmp_path / "CottonMoss_test_turbo.safetensors"
    model.touch()
    encoder = tmp_path / "text.safetensors"
    encoder.touch()
    engine = Engine("", "", tmp_path / "out")
    sd = Mock()
    sd.CLIPType = NS(MOSS_IMAGE="moss")
    sd.load_diffusion_model.side_effect = RuntimeError("phase 2")
    clip = sd.load_clip.return_value
    clip.tokenize.side_effect = lambda s: s
    clip.encode_from_tokens_scheduled.side_effect = lambda s: [
        [torch.tensor([len(s)]), {"attention_mask": torch.ones(2), "pooled_output": None}]]
    monkeypatch.setitem(sys.modules, "comfy.sd", sd)
    monkeypatch.setattr(mod, "free_memory", lambda: None)
    monkeypatch.setattr(mod, "afford_ram", lambda *a, **kw: NS(reason="ok"))
    engine._comfy = (sd, None, None, None)
    engine.apply_loras = lambda m, c, r: (m, c, [])
    req = Request("tram", model_path=str(model), base="MOSS Image", ddrk_profile="detail")
    req.cache_text = True
    def encode():
        with pytest.raises(RuntimeError, match="phase 2"):
            engine._split(req, {"text": str(encoder)}, mod.Result(), time.monotonic())
    encode()
    encode()
    assert sd.load_clip.call_count == 1
    req.prompt = "maker"
    encode()
    assert clip.encode_from_tokens_scheduled.call_count == 3
    encoder.write_bytes(b"changed")
    encode()
    assert clip.encode_from_tokens_scheduled.call_count == 5
    req.cache_text = False
    encode()
    assert clip.encode_from_tokens_scheduled.call_count == 7
    req.cache_text = True
    req.loras = [("test", 0.5)]
    encode()
    assert clip.encode_from_tokens_scheduled.call_count == 9
    req.loras = []
    threads = torch.get_num_threads()
    monkeypatch.setattr(torch, "get_num_threads", lambda: threads + 1)
    encode()
    assert clip.encode_from_tokens_scheduled.call_count == 11
    encode()
    assert clip.encode_from_tokens_scheduled.call_count == 11


def test_batch_reports_failed_restore(tmp_path, monkeypatch):
    from ely.core.scope import reset_role, set_role
    from modules.studio.imagegen.comics import batch
    from modules.studio.imagegen.studio import StudioMixin
    models = Mock(current="original")
    models.alive.return_value = False
    models.model_start.return_value = "ОШИБКА: нет памяти"
    studio = StudioMixin()
    studio._runtime_problem = lambda: ""
    studio._jobs = {}
    studio.ctx = NS(home=tmp_path)
    studio._models_service = lambda: models
    studio._draw_in = Mock(return_value=("one.png", "ok"))
    monkeypatch.setattr(batch.creative, "submit", lambda job, kind, scope, run, cancel: run())
    token = set_role("admin")
    try:
        task = batch.submit(studio, {"action": "comic_batch", "frames": [{"prompt": "tram"}]})
    finally:
        reset_role(token)
    info = studio._api_job(task)
    assert info["paths"] == ["one.png"]
    assert "нет памяти" in info["text"]
    assert info["state"] == "ошибка"
    models.model_start.assert_called_once_with("original")


def test_job_expiry(monkeypatch):
    import time

    from modules.studio.imagegen.studio import StudioMixin, creative
    studio = StudioMixin()
    studio._runtime_problem = lambda: ""
    studio._jobs = {"old": {"finished": time.time()-2*86400}, "running": {"state": "идёт"},
                    "book": {"paths": ["one.png"], "finished": 1}, "fresh": {"finished": time.time()}}
    monkeypatch.setattr(creative, "submit", lambda *a: a[-1]())
    info = studio._api_draw({"prompt": "tram"})
    assert "old" not in studio._jobs
    assert all(k in studio._jobs for k in ("running", "book", "fresh"))
    assert studio._api_job(info)["text"] == "Отменено"


def test_stop_before_loan(tmp_path, monkeypatch):
    from ely.core.scope import reset_role, set_role
    from modules.studio.imagegen.comics import batch
    from modules.studio.imagegen.studio import StudioMixin
    studio = StudioMixin()
    studio._runtime_problem = lambda: ""
    studio._jobs = {}
    studio.ctx = NS(home=tmp_path)
    models = Mock(current="chat")
    models.alive.return_value = False
    studio._models_service = lambda: models
    studio._translate = lambda s: (studio._comic_stops[next(iter(studio._jobs))].set() or "tram")
    monkeypatch.setattr(batch.creative, "submit", lambda job, kind, scope, run, cancel: run())
    token = set_role("admin")
    try:
        task = batch.submit(studio, {"action": "comic_batch", "frames": [{"prompt": "трамвай"}]})
    finally:
        reset_role(token)
    assert studio._api_job(task)["state"] == "остановлено"
    models.release_vram.assert_not_called()


def test_comic_records_applied(tmp_path):
    import json

    from modules.studio.imagegen.comics.book import record

    path = tmp_path / "imagine-9.png"
    card = {"request": {"prompt": "translated", "seed": 9, "model_path": "/local/file",
                        "reference": "/private/src.png", "ddrk_profile": "detail"},
            "applied": {"scheduler": "ddrk_beta12_arc", "steps": 16, "cfg": 3}}
    path.with_suffix(".json").write_text(json.dumps(card))
    panel = {"history": []}
    record(NS(keep=lambda _: "assets/a.png"), panel, path, {"prompt": "оригинал", "seed": 0})
    ver = panel["history"][0]
    assert ver["prompt"] == "оригинал" and ver["seed"] == 9
    assert ver["applied"]["prompt"] == "translated" and ver["applied"]["steps"] == 16
    assert "/private/" not in str(ver) and "/local/" not in str(ver)


def test_desktop_profiles():
    from pathlib import Path
    app = Path(__file__).resolve().parents[1] / "desktop/app"
    root = (app/"ui/app.slint").read_text()
    view = (app/"ui/imagine.slint").read_text()
    rust = (app/"src/imagine.rs").read_text()
    assert "ddrk-profile: root.im-ddrk-profile" in root
    assert 'root.act("ddrk-profile"' in view and "Best Arc" in view
    assert 'body["ddrk_profile"]' in rust and 'body["cfg"]' in rust
    assert 'd["position"]' in rust and 'd["work_seconds"]' in rust
    assert 'r["ddrk_profile"]' in rust and "set_im_ddrk_profile" in rust


def test_desktop_gallery_decode():
    from pathlib import Path
    rust = (Path(__file__).resolve().parents[1]/"desktop/app/src/imagine.rs").read_text()
    gallery = rust.split("fn load_gallery(", 1)[1].split("fn passport_of(", 1)[0]
    assert "gallery_thumbnail(&path)" in gallery
    assert "load(&path, 320, 300)" not in gallery


def test_mask_after_decode(tmp_path, monkeypatch):
    torch = pytest.importorskip("torch")
    from PIL import Image

    from modules.studio.imagegen import engine as core
    src, stencil = tmp_path / "src.png", tmp_path / "stencil.png"
    original = Image.new("RGB", (32, 32), (13, 102, 243))
    original.save(src)
    alpha = Image.new("L", original.size, 0)
    alpha.paste(255, (10, 12, 20, 22))
    alpha.save(stencil)
    e = Engine("", "", tmp_path)
    e._comfy = (None, None, None, None)
    monkeypatch.setattr(core, "snap", lambda *a: (32, 32))
    monkeypatch.setattr(core, "latent_spec", lambda *a: {"spacial": 8})
    request = Request(prompt="tram", model_path="model", reference=str(src), mask=str(stencil))
    vae = NS(encode=lambda x: x, decode=lambda x: torch.ones_like(x))
    x, mask, _ = e._make_latent(None, request, vae)
    assert tuple(mask.shape) == (1, 1, 32, 32)
    assert 0 < mask[0, 0, 12, 9] < 1
    result = e._decode(vae, x, "mask.png")
    with Image.open(result) as image:
        expected = original.copy()
        expected.paste("white", (10, 12, 20, 22))
        assert image.tobytes() == expected.tobytes()
    with Image.open(e._decode(vae, x, "next.png")) as other:
        assert other.getpixel((0, 0)) == (255, 255, 255)
    request.mask = str(tmp_path / "gone.png")
    with pytest.raises((ValueError, FileNotFoundError)):
        e._make_latent(None, request, vae)
    with pytest.raises(ValueError, match="маск"):
        e._make_latent(None, request, None)


def test_auto_pair_reaches_solver_and_keeps_overrides(monkeypatch):
    req = Request("tram", base="MOSS Image", sampler_engine="ddrk", ddrk_profile="auto",
                  auto_hint={"steps": 5, "cfg": 2., "support": 8, "examples": 10, "turbo": True})
    node = Mock()
    node.sample_auto.return_value = ({"samples": "done"}, "ok")
    def settings(model, latent, **kw):
        return {"steps": kw['steps'] or 24, "cfg": kw['cfg'] or 3.5,
                    "turbo": kw["model_type"].startswith("turbo"),
                    "note": "checkpoint unmatched, using generic Auto"}
    module = NS(_auto_settings=settings, DDRKOmegaAutoNode=lambda: node)
    monkeypatch.setattr(ddrk, "_profile_module", lambda: module)

    def sample():
        _, _, report = ddrk.sample_profile("", req, None, [], [], None, 1., None)
        args = node.sample_auto.call_args.kwargs
        return (args["steps"], args["cfg"], args["model_type"]), report

    actual, report = sample()
    assert actual == (5, 2., "turbo / lightning / few-step")
    assert report["turbo"] and report["steps_auto"] and report["cfg_auto"]
    assert report["auto_source"] == "examples" and report["support"] == 8
    req.steps = 7
    actual, report = sample()
    assert actual[:2] == (7, 2.) and not report["steps_auto"]
    req.steps, req.cfg = 0, 1.3
    actual, report = sample()
    assert actual[:2] == (5, 1.3) and not report["cfg_auto"]
    req.steps = 11
    actual, report = sample()
    assert actual[:2] == (11, 1.3) and report["auto_source"] == "manual"
    req.steps, req.cfg = 0, 0.
    req.auto_hint = {"turbo": True}
    assert sample()[0] == (0, 0., "turbo / lightning / few-step")
    req.auto_hint = {"steps": 28, "cfg": 6., "support": 5, "examples": 6, "turbo": False}
    assert sample()[0] == (28, 6., "auto / checkpoint")
    req.ddrk_profile = "balanced"
    assert sample()[0] == (0, 0., "auto / checkpoint")
    req.ddrk_profile = "auto"
    module._auto_settings = Mock(return_value={"turbo": True, "steps": 12, "cfg": 3.})
    assert sample()[0] == (0, 0., "auto / checkpoint")


def test_paired_evidence_rejects_ties_duplicates_and_unrelated_examples():
    from modules.studio.imagegen.registry import _paired_examples
    def evidence(pairs, turbo=False):
        images = [{"id": i, "meta": {"steps": n, "cfgScale": c}} for i, (n, c) in enumerate(pairs)]
        images += images[:1] * 8
        images += [{"id": 99, "meta": {"steps": 10, "cfgScale": 3, "Model hash": "bbbbbbbb"}}]
        return _paired_examples(images, turbo, "a"*64)
    assert not evidence([(6, 1)] * 3 + [(8, 2)] * 3)
    assert not evidence([(6, 1), (None, 1), (True, 2), (12, "nan"), (10, None)])
    assert not evidence([(30, 6)] * 3, turbo=True)
    assert evidence([("26", "5.5")] * 3 + [(60, 12)]) == {
        "steps": 26, "cfg": 5.5, "support": 3, "examples": 4}


def test_auto_marker_is_not_a_substring():
    from modules.studio.imagegen.registry import _is_turbo

    assert _is_turbo("Turbo10-fp8") and _is_turbo("REDMOSS6 Turbo")
    assert not _is_turbo("Non-Turbo") and not _is_turbo("no lightning")
    assert not _is_turbo("Turbot") and not _is_turbo("lightningless")
