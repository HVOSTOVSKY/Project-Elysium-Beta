"""Use DDRK Omega as an Imagine sampler."""
from __future__ import annotations

import importlib.util
import logging
from functools import lru_cache
from pathlib import Path

from ely.core import quiet

from . import qwen21

_log = logging.getLogger("ely.imagegen.ddrk")

QUALITY = ("fast", "balanced", "best")

REFINE_SCALE = 1.33
REFINE_DENOISE = 0.35

REFINE_BASES = ("Krea 2", "Anima")
CHARACTER = ("neutral", "sharp", "smooth")
ORDER3_MIN_STEPS = 5

FLAT_STYLES = ("pixel art", "pixel-art", "пиксель", "pixelart", "flat color",
               "flat shading", "vector art", "line art", "lineart",
               "logo", "icon", "sprite", "плоск")

def configure(request, *, explicit_steps: int) -> None:
    """Set the model defaults after reference and comic conditioning."""
    if request.base == qwen21.BASE:
        request.steps, request.cfg, request.sampler = 8, 1.0, "euler"
        request.flow_shift = 0.0
    elif (request.base == "MOSS Image" and request.sampler_engine == "ddrk"
          and request.quality == "fast" and not explicit_steps
          and request.denoise == 1.0 and not any((
              request.reference, request.references, request.style_refs, request.edit,
              request.hold, request.moss_control, request.mask))):
        request.steps = min(request.steps or 10, 10)
        request.cfg = request.cfg or 2.5


@lru_cache(maxsize=4)
def _load_node(path: Path):
    """Keep each ComfyUI node local to its installation and out of sys.path."""
    spec = importlib.util.spec_from_file_location("_ely_ddrk_sampler", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load DDRK from {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _module(comfy_root: str):
    path = Path(comfy_root) / "custom_nodes/ddrk-omega-sampler/ddrk_omega/sampler.py"
    try:
        return _load_node(path.resolve(strict=True)) if path.is_file() else None
    except Exception as fault:
        quiet.warn(_log, "ddrk._module: %s", fault)
        return None


def node_version(comfy_root: str) -> str:

    import re
    path = Path(comfy_root) / "custom_nodes/ddrk-omega-sampler/ddrk_omega/sampler.py"
    try:
        with path.open(encoding="utf-8") as f:
            head = f.read(400)
    except OSError:
        return ""
    found = re.search(r"v(\d+\.\d+\.\d+)", head)
    return found.group(1) if found else ""

def available(comfy_root: str) -> bool:
    return _module(comfy_root) is not None

def is_flow_matching(model) -> bool:

    try:
        return float(model.get_model_object("model_sampling").sigma_max) <= 5.0
    except Exception as fault:
        quiet.warn(_log, "ddrk.is_flow_matching: %s", fault)
        return True

def is_flat_style(prompt: str) -> bool:
    """Detect flat artwork that requires disabling the edge mask."""
    low = str(prompt or "").lower()
    return any(word in low for word in FLAT_STYLES)

def settings(quality: str, character: str, steps: int, is_edm: bool,
             hc3: bool = False) -> dict:

    if is_edm:

        by_quality = {"fast": ("hc3" if hc3 else "euler", 2, 0.0),
                      "balanced": ("heun", 2, 0.0),
                      "best": ("rk4", 2, 0.0)}
    else:

        fm = "hc3" if hc3 else "hc2"
        by_quality = {"fast": (fm, 2, 0.0),
                      "balanced": (fm, 2, 0.0),
                      "best": (fm, 2, 0.0)}
    integrator, order, sigma_adapt = by_quality[quality]
    sharpness, saber = {"neutral": (0.0, 0.0),
                        "sharp": (0.12, 0.0),
                        "smooth": (0.0, 0.10)}[character]
    return {"integrator": integrator, "hc2_max_order": order,
            "sigma_adapt": sigma_adapt, "sharpness": sharpness,
            "saber_fusion": saber}

def knows_hc3(module) -> bool:
    """Check whether the installed node supports HC3 integration (1.10+)."""
    try:
        choices = module.DDRKOmegaUnifiedKSamplerNode.INPUT_TYPES()[
            "required"]["integrator"][0]
        return "hc3" in choices
    except (AttributeError, KeyError, IndexError, TypeError):
        return hasattr(module, "_hc3_trust")

def knows_refine(module) -> bool:
    """Check whether the installed node supports a second pass (1.9.0+)."""
    import inspect
    try:
        node = module.DDRKOmegaUnifiedKSamplerNode
        return "refine_scale" in inspect.signature(node.sample).parameters
    except (AttributeError, TypeError, ValueError):
        return False

def refine(quality: str, steps: int, is_edm: bool, base: str) -> dict:
    """Enable a quality pass only for tested flow matching families in best mode."""
    if quality != "best" or is_edm or base not in REFINE_BASES:
        return {"refine_scale": 1.0, "refine_denoise": REFINE_DENOISE,
                "refine_steps": 5}
    return {"refine_scale": REFINE_SCALE, "refine_denoise": REFINE_DENOISE,
            "refine_steps": max(4, int(round(steps * 0.4)))}

def effective_integrator(integrator: str, steps: int, is_edm: bool) -> str:

    if steps <= 6 and integrator not in ("hc2", "hc3", "arc"):
        return "euler"
    if is_edm and steps <= 10 and integrator == "rk4":
        return "heun"
    return integrator

BETA_FROM_CFG = 1.5

def schedule(module, is_edm: bool, cfg: float = 0.0) -> tuple[str, bool, str]:

    if is_edm:
        return "ddrk_auto", False, ""
    known = getattr(module, "_KNOWN_SCHEDULERS", ())
    if cfg >= BETA_FROM_CFG and "ddrk_model_beta" in known:
        return "ddrk_model_beta", False, ""
    if "ddrk_model" in known:
        return "ddrk_model", False, ""
    return ("ddrk_auto", True,
            "нода DDRK старше 1.8.0: расписание старое (cosine), обнови ноду")

EXTRA_KNOBS = ("integrator", "hc2_max_order", "sigma_adapt", "sharpness",
               "saber_fusion", "scheduler_type", "hc2_free_corrector",
               "hc2_space", "refine_scale", "refine_denoise", "refine_steps",
               "limiter_kappa")


PROFILES = ("auto", "fast", "balanced", "best", "detail")


# Check before unloading Eliza. DDRK Omega also checks the loaded
# model architecture and rejects patched models.
_DETAIL_MIN_STEPS = {
    ("MOSS Image", "cottonmoss_test_turbo.safetensors"): 12,
    ("Krea 2", "krea2animeuwuturbo_turbo10int8.safetensors"): 8,
}


def profile_error(profile, *, edit=False, mask="", loras=None, reference="", sampler="", cfg=0.0,
                  steps=0, base="", checkpoint=""):
    if not profile:
        return "Ручной CFG доступен в профиле DDRK" if cfg else ""
    if profile not in PROFILES:
        return "Неизвестный профиль DDRK"
    if not 0 <= cfg <= 30:
        return "CFG для DDRK должен быть от 0 до 30"
    if steps < 0:
        return "Задай число шагов или оставь поле пустым"
    if sampler:
        return "Выбери ручной сэмплер или профиль DDRK"
    if edit or mask:
        return "Для правки и маски выбери обычный режим Imagine"
    if profile == "detail" and (loras or reference):
        return "Best Arc требует чистые CottonMoss или Krea 2 без LoRA и образцов"
    if profile == "detail" and checkpoint:
        minimum = _DETAIL_MIN_STEPS.get((base, checkpoint.casefold()))
        if not minimum:
            return "Best Arc рассчитан на CottonMoss Test Turbo и Krea 2 Anime UWU Turbo INT8"
        if steps and steps < minimum:
            return f"Для Best Arc нужно минимум {minimum} шагов. Оставь поле пустым для автонастройки."
    return ""


def _profile_module():
    """Explicit profiles use the same pinned Auto implementation in each installation."""
    return _load_node(Path(__file__).parent / "vendor/ddrk_omega/sampler.py")


def _tune_auto(module, model, latent, request, options, settings):
    """Keep tested checkpoint presets and inherently few-step architectures first."""
    preset = settings.get("turbo") and settings.get("model_class") not in getattr(module, "_AUTO_FEW_STEP", {})
    source = "checkpoint" if preset else "architecture"
    hint = {} if settings.get("turbo") else request.auto_hint
    manual = request.steps and request.cfg
    if hint.get("turbo"):
        options["model_type"] = "turbo / lightning / few-step"
        source = "turbo"
    if hint.get("steps") and not manual:
        options["steps"] = request.steps or hint["steps"]
        options["cfg"] = request.cfg or hint["cfg"]
        source = "examples"
    if source in ("turbo", "examples"):
        settings = module._auto_settings(model, latent, **options)
        if source == "examples":
            settings.update(support=hint["support"], examples=hint["examples"],
                            note=f"checkpoint examples: {hint['support']}/{hint['examples']}")
        else:
            settings["note"] = "few-step checkpoint marker"
    settings.update(steps_auto=not request.steps, cfg_auto=not request.cfg,
                    auto_source="manual" if manual else source)
    return options, settings


def sample_profile(comfy_root, request, model, positive, negative, latent, denoise, mask):
    """Zero steps and CFG let Auto select the checkpoint defaults."""
    profile = request.ddrk_profile
    if profile not in PROFILES or request.ddrk_extra:
        raise ValueError("DDRK: выбери профиль или ручные параметры абляции")
    if request.edit or mask is not None or request.mask:
        raise ValueError("Для правки и маски выбери обычный режим Imagine")
    if profile == "detail" and (denoise != 1 or request.loras or request.lora_files or
                                request.reference or request.style_refs or request.references or request.hold):
        raise ValueError("Best Arc требует чистый чекпойнт без LoRA и образцов, denoise 1")
    module = _profile_module()
    if not hasattr(module, "_auto_settings") or not hasattr(module, "DDRKOmegaAutoNode"):
        raise RuntimeError("Нет DDRK Omega Auto с профилями чекпойнтов. Обнови ноду DDRK.")
    quality = request.quality if profile == "auto" else profile
    if quality == "detail":
        quality = "best / Arc detail"
    options = {"quality": quality, "model_type": "auto / checkpoint", "steps": request.steps, "cfg": request.cfg}
    settings = module._auto_settings(model, latent, **options)
    if profile == "auto":
        options, settings = _tune_auto(module, model, latent, request, options, settings)
    if settings.get("refine_scale", 1.0) > 1.0 and (denoise < 1 or request.reference):
        raise ValueError("DDRK: второй проход изменит образец. Выбери Balanced.")
    out, note = module.DDRKOmegaAutoNode().sample_auto(
        model=model, positive=positive, negative=negative, latent_image={"samples": latent},
        seed=request.seed, denoise=denoise, **options)
    if profile == "auto" and hasattr(module, "_auto_summary"):
        note = module._auto_summary(settings, float(denoise))
    applied = dict(settings, sampler_engine="ddrk", ddrk_profile=profile,
                   quality=quality, character="neutral", denoise=denoise)
    return out["samples"], note, applied


def sample(comfy_root: str, model, positive, negative, latent, seed: int,
           steps: int, cfg: float, quality: str = "balanced",
           character: str = "neutral", prompt: str = "",
           telemetry: bool = False, tag: str = "", base: str = "",
           extra: dict | None = None, denoise: float = 1.0,
           noise_mask=None, applied: dict | None = None):

    arc = extra and (extra.get("integrator") == "arc" or str(extra.get("scheduler_type", "")).endswith("_arc"))
    module = _profile_module() if arc else _module(comfy_root)
    if module is None:
        return None, "DDRK не установлен"
    quality = quality if quality in QUALITY else "balanced"
    character = character if character in CHARACTER else "neutral"
    edm = not is_flow_matching(model)
    hc3 = knows_hc3(module)
    params = settings(quality, character, steps, edm, hc3=hc3)
    second = refine(quality, steps, edm, base)
    if second["refine_scale"] > 1.0 and not knows_refine(module):

        second["refine_scale"] = 1.0
    try:
        denoise = max(0.05, min(1.0, float(denoise)))
    except (TypeError, ValueError):
        denoise = 1.0
    flat = is_flat_style(prompt)
    scheduler, auto_shift, stale = schedule(module, edm, cfg)

    extra = dict(extra or {})
    unknown = sorted(set(extra) - set(EXTRA_KNOBS))
    if unknown:
        return None, f"DDRK: неизвестные ручки абляции: {', '.join(unknown)}"
    supported = getattr(module, "_KNOWN_SCHEDULERS", ())
    full = noise_mask is None and denoise == 1.0
    if base == qwen21.BASE:
        turbo = "ddrk_qwen21_turbo"
        if (edm or not full or steps != 8 or cfg != 1.0 or turbo not in supported
                or extra.get("scheduler_type", turbo) != turbo
                or extra.get("integrator", "euler") != "euler"
                or extra.get("refine_scale", 1.0) != 1.0):
            return None, "Qwen 2.1 Turbo: использую штатное расписание ComfyUI"
        scheduler, auto_shift, stale = turbo, False, ""
        params["integrator"] = "euler"
    elif (base == "MOSS Image" and full and not edm and hc3 and 0 < steps <= 10
          and "ddrk_beta_tail" in supported):
        scheduler, auto_shift, stale = "ddrk_beta_tail", False, ""
    scheduler = str(extra.pop("scheduler_type", scheduler))
    for key in ("refine_scale", "refine_denoise", "refine_steps"):
        if key in extra:
            second[key] = extra.pop(key)

    if noise_mask is not None or denoise < 1.0:
        second["refine_scale"] = 1.0
    free = bool(extra.pop("hc2_free_corrector", False))
    space = str(extra.pop("hc2_space", "ve"))
    kappa = float(extra.pop("limiter_kappa", 1.0))
    params.update(extra)
    optional: dict[str, object] = {}
    import inspect
    known = inspect.signature(module.DDRKOmegaUnifiedKSamplerNode.sample
                              ).parameters
    if "hc2_free_corrector" in known:
        optional["hc2_free_corrector"] = free
    if "hc2_space" in known:
        optional["hc2_space"] = space
    try:
        node = module.DDRKOmegaUnifiedKSamplerNode()
        latent_image = {"samples": latent}

        if noise_mask is not None:
            latent_image["noise_mask"] = noise_mask
        out, = node.sample(
            model=model, positive=positive, negative=negative,
            latent_image=latent_image, seed=seed, steps=steps, cfg=cfg,

            denoise=denoise, scheduler_type=scheduler, flow_shift=3.0,
            auto_flow_shift=auto_shift, integrator=params["integrator"],
            sde_strength=0.0, sharpness=params["sharpness"],

            warmup_steps=0, auto_optimize=False, smart_defaults=False,
            saber_fusion=params["saber_fusion"], saber_mode="auto",

            use_ema_saber=True, ema_decay=0.7, dyn_thresh_percentile=1.0,
            latent_rescale=0.0, limiter_kappa=kappa, restart_repeats=0,
            restart_steps=3, restart_t_min=0.10, restart_t_max=0.35,
            hc2_corrector=0.0, sigma_adapt=params["sigma_adapt"],
            hc2_max_order=params["hc2_max_order"], momentum_beta=0.0,
            sde_seed=-1, s_churn=0.0, s_tmin=0.0, s_tmax=999999.0,
            s_noise=1.0,

            content_aware=not flat,

            debug_mode=bool(telemetry), debug_tag=tag or "elysium",
            beta_a=2.0, beta_b=1.0, **optional,
            **({} if second["refine_scale"] <= 1.0 else second))
        if applied is not None:
            applied.update(sampler_engine="ddrk", quality=quality, character=character,
                           steps=steps, cfg=cfg, denoise=denoise, scheduler=scheduler,
                           integrator=effective_integrator(params["integrator"], steps, edm),
                           refine_scale=second["refine_scale"])
            if second["refine_scale"] > 1.0:
                applied.update(second)
        params["scheduler"] = scheduler
        note = describe(quality, character, steps, edm, params,
                        flat=flat, telemetry=bool(telemetry),
                        refined=second["refine_scale"] > 1.0, base=base)
        return out["samples"], (f"{note}; {stale}" if stale else note)
    except Exception as error:
        return None, f"DDRK не справился: {type(error).__name__}: {error}"

def describe(quality: str, character: str, steps: int, is_edm: bool,
             params: dict, flat: bool = False, telemetry: bool = False,
             refined: bool = False, base: str = "") -> str:

    family = "EDM" if is_edm else "Flow Matching"
    asked = params["integrator"]
    used = effective_integrator(asked, steps, is_edm)

    line = f"DDRK: {quality}/{character}, {family}, {used}"
    if used == "hc2":
        line += f" порядка {params['hc2_max_order']}"
    elif used == "hc3":
        line += " (третий порядок за вызов на шаг)"
    elif used == "arc":
        line += " (экспериментальный, один вызов на шаг)"
    if params.get("scheduler"):
        line += f", {params['scheduler']}"
    if params.get("scheduler") in ("ddrk_model", "ddrk_model_beta"):
        line += ", расписание модели"
        if params.get("scheduler") == "ddrk_model_beta":
            line += " (beta: гуще у концов, мельче последний прыжок)"
    notes = []
    if used != asked:
        notes.append(f"на {steps} шагах нода заменяет {asked} на {used}: "
                     f"старшему интегратору не хватает шагов окупить "
                     f"лишние вызовы модели")
    if refined:
        notes.append(f"второй проход: холст ×{REFINE_SCALE}, переписывается "
                     f"{int(REFINE_DENOISE * 100)} %, картинка выйдет крупнее "
                     f"и примерно в 1.7 раза дольше")
    elif not is_edm and quality == "best":
        notes.append(f"второй проход проверен только на {', '.join(REFINE_BASES)}"
                     f"{f'; у {base} его нет' if base else ''} — «лучше» здесь "
                     f"совпадает с «обычно»")
    if not is_edm and quality == "balanced" and base not in (qwen21.BASE, "MOSS Image"):

        notes.append("«обычно» сейчас совпадает с «быстро»: подстройка "
                     "шагов выключена, пока исправленный регулятор не "
                     "проверен на картинках")
    if is_edm and character == "sharp":
        notes.append("на EDM резкость отключена по замыслу, выбор ничего "
                     "не меняет")
    if is_edm and used == "rk4":
        notes.append("на EDM это RK4 — четыре вызова модели на шаг, "
                     "вчетверо дольше")
    if character == "smooth":
        notes.append("мягкость сужает динамический диапазон: глаже тени, "
                     "меньше деталей; для текста и графики не годится")
    if flat and params.get("saber_fusion", 0.0) > 0:

        notes.append("плоский стиль: краевая маска выключена, иначе на "
                     "пиксель-арте она видит край в каждом пикселе")
    if telemetry:
        notes.append("телеметрия включена — JSON, CSV и сводка лягут "
                     "в output-папку ComfyUI")
    return line + ("; " + "; ".join(notes) if notes else "")
