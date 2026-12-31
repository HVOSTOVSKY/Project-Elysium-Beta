"""Exercise model-specific schedules at the Imagine to DDRK boundary."""

from types import SimpleNamespace

import pytest

from modules.studio.imagegen import ddrk, qwen21
from modules.studio.imagegen.engine import Request


@pytest.fixture
def node(monkeypatch):
    calls = []

    class Unified:
        def sample(self, **options):
            calls.append(options)
            return (options["latent_image"],)

    module = SimpleNamespace(
        DDRKOmegaUnifiedKSamplerNode=Unified,
        _hc3_trust=True,
        _KNOWN_SCHEDULERS={"ddrk_model", "ddrk_model_beta", "ddrk_beta_tail",
                           "ddrk_beta_sqrt", "ddrk_qwen21_turbo", "ddrk_edm_angle"},
    )
    monkeypatch.setattr(ddrk, "_module", lambda root: module)
    return module, calls


def render(base, steps, *, sigma=1.0, **kwargs):
    model = SimpleNamespace(get_model_object=lambda _: SimpleNamespace(sigma_max=sigma))
    return ddrk.sample("", model, [], [], 42, 101, steps, 1.0 if base == qwen21.BASE else 2.5,
                       base=base, **kwargs)


def test_qwen_uses_fixed_schedule_and_respects_comfy(node):
    req = Request("city", base=qwen21.BASE, sampler_engine="ddrk", quality="best")
    ddrk.configure(req, explicit_steps=0)
    assert (req.steps, req.cfg, req.sampler_engine, req.sampler) == (8, 1.0, "ddrk", "euler")
    result, note = render(req.base, req.steps, quality=req.quality)
    assert result == 42 and "ddrk_qwen21_turbo" in note
    call, = node[1]
    assert call["scheduler_type"] == "ddrk_qwen21_turbo"
    assert call["integrator"] == "euler" and call["auto_flow_shift"] is False
    assert call.get("refine_scale", 1) == 1
    req.sampler_engine = "comfy"
    ddrk.configure(req, explicit_steps=0)
    assert req.sampler_engine == "comfy"


@pytest.mark.parametrize("case", ["old", "partial", "mask", "steps", "edm"])
def test_qwen_keeps_native_fallback_for_incompatible_jobs(node, case):
    if case == "old":
        node[0]._KNOWN_SCHEDULERS.remove("ddrk_qwen21_turbo")
    result, note = render(qwen21.BASE, 7 if case == "steps" else 8, sigma=14 if case == "edm" else 1,
                          denoise=0.45 if case == "partial" else 1, noise_mask=object() if case == "mask" else None)
    assert result is None and "Qwen" in note and not node[1]


def test_moss_short_mode_and_long_run(node):
    req = Request("city", base="MOSS Image", steps=25, cfg=2.5, sampler_engine="ddrk", quality="fast")
    ddrk.configure(req, explicit_steps=0)
    assert req.steps == 10
    assert render(req.base, req.steps)[0] == 42
    assert node[1][-1]["scheduler_type"] == "ddrk_beta_tail"
    assert node[1][-1]["integrator"] == "hc3"
    req.steps = 25
    ddrk.configure(req, explicit_steps=25)
    assert req.steps == 25
    render(req.base, 25)
    assert node[1][-1]["scheduler_type"] == "ddrk_model_beta"
    render(req.base, 10, extra={"scheduler_type": "ddrk_beta_sqrt"})
    assert node[1][-1]["scheduler_type"] == "ddrk_beta_sqrt"
    node[0]._KNOWN_SCHEDULERS.remove("ddrk_beta_tail")
    render(req.base, 10)
    assert node[1][-1]["scheduler_type"] == "ddrk_model_beta"


@pytest.mark.parametrize("changes", [{"reference": "ref"}, {"edit": True}, {"mask": "mask"},
                                     {"sampler_engine": "comfy"}, {"quality": "balanced"}])
def test_moss_existing_routes_keep_their_steps(changes):
    req = Request("city", base="MOSS Image", steps=25, cfg=2.5, sampler_engine="ddrk", quality="fast")
    for name, value in changes.items():
        setattr(req, name, value)
    ddrk.configure(req, explicit_steps=0)
    assert req.steps == 25


def test_angle_is_opt_in_on_edm(node):
    render("SDXL", 18, sigma=14, extra={"scheduler_type": "ddrk_edm_angle", "integrator": "hc3"})
    assert node[1][-1]["scheduler_type"] == "ddrk_edm_angle"
    render("SDXL", 18, sigma=14)
    assert node[1][-1]["scheduler_type"] == "ddrk_auto"


def test_missing_node_does_not_borrow_another_installation(tmp_path, monkeypatch):
    import sys

    monkeypatch.setattr(sys, "path", sys.path.copy())
    monkeypatch.setitem(sys.modules, "ddrk_omega", SimpleNamespace(sampler=object()))
    assert ddrk._module(str(tmp_path)) is None


@pytest.mark.parametrize("extra", [{"integrator": "hc3"}, {"refine_scale": 1.33},
                                    {"scheduler_type": "ddrk_model_beta"}])
def test_no_mixed_turbo_schedules(node, extra):
    result, note = render(qwen21.BASE, 8, extra=extra)
    assert result is None and "Qwen" in note and not node[1]


def test_moss_preserves_denoise_and_reports_schedule(node):
    req = Request("city", base="MOSS Image", steps=25, cfg=2.5, sampler_engine="ddrk",
                  denoise=0.5, quality="fast")
    ddrk.configure(req, explicit_steps=0)
    assert req.steps == 25
    _, note = render(req.base, 10, denoise=req.denoise)
    assert node[1][-1]["scheduler_type"] == "ddrk_model_beta"
    assert "ddrk_model_beta" in note and "совпадает" not in note


def test_comfy_roots_load_independent_nodes(tmp_path, monkeypatch):
    import sys

    original = sys.path.copy()
    monkeypatch.setattr(sys, "path", original.copy())
    roots = [tmp_path / "one", tmp_path / "two"]
    for root in roots:
        package = root / "custom_nodes/ddrk-omega-sampler/ddrk_omega"
        package.mkdir(parents=True)
        (package / "sampler.py").write_text(f"ORIGIN = {root.name!r}\n")
    first, second = [ddrk._module(str(root)) for root in roots]
    assert first.ORIGIN == "one" and second.ORIGIN == "two"
    assert first is ddrk._module(str(roots[0]))
    assert sys.path == original


def test_standalone_imagine_installs_exact_sampler_and_license(tmp_path):
    import hashlib
    from pathlib import Path

    from ely.install import install, static_asset
    from tools.package_modules import package

    archive = package("imagegen", tmp_path)
    install(archive, hashlib.sha256(archive.read_bytes()).hexdigest(), tmp_path)
    vendor = Path("vendor/ddrk_omega")
    installed = tmp_path / "plugins/imagegen" / vendor
    source = Path(ddrk.__file__).parent / vendor
    for name in ("sampler.py", "DDRK.LICENSE"):
        assert (installed / name).read_bytes() == (source / name).read_bytes()
    assert not static_asset("imagegen", str(vendor / "other.py"))
    assert not static_asset("music", str(vendor / "sampler.py"))
