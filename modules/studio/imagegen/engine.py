"""Run the Imagine generation loop using the ComfyUI loader."""
from __future__ import annotations

import contextlib
import gc
import logging
import os
import re
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from itertools import count
from pathlib import Path
from typing import Any

from ely.core import quiet

from . import qwen21
from .budget import Verdict, afford_ram, file_gb, plan_phases
from .latent import latent_shape, latent_spec, snap
from .parts import FAMILY_PARTS, components, family, tensor_names, workflow_only
from .paths import ModelRoots, file_present, find_weight, library_paths

_log = logging.getLogger("ely.imagegen.engine")

SAMPLER_ALIASES = {
    "euler a": "euler_ancestral", "euler_a": "euler_ancestral",
    "dpm++ 2m": "dpmpp_2m", "dpm++ 2m karras": "dpmpp_2m",
    "dpm++ sde": "dpmpp_sde", "dpm++ 2m sde": "dpmpp_2m_sde",
    "lcm": "lcm", "ddim": "ddim", "heun": "heun", "euler": "euler",
}
DEFAULT_SAMPLER = "euler"
DEFAULT_SCHEDULER = "normal"

MEDIA_DELIVERY_WAIT = 780.0

TEXT_ON_CPU_GB = 3.0

@dataclass
class Request:
    """Describe a render and let the registry supply missing numeric settings."""
    prompt: str
    negative: str = ""
    model_path: str = ""
    base: str = ""
    width: int = 1024
    height: int = 1024
    steps: int = 0
    cfg: float = 0.0
    sampler: str = ""
    scheduler: str = ""
    seed: int = 0
    loras: list[tuple[str, float]] = field(default_factory=list)

    lora_files: dict[str, str] = field(default_factory=dict)

    references: list[str] = field(default_factory=list)
    reference: str = ""
    denoise: float = 1.0

    edit: bool = False
    edit_latent: object = None

    freeing_gb: float = 0.0
    mask: str = ""

    hold: str = ""
    hold_strength: float = 0.0
    guide_latent: object = None

    moss_control: str = ""
    control_image: object = None

    style_refs: list[str] = field(default_factory=list)
    style_strength: float = 1.0
    sampler_engine: str = "comfy"

    flow_shift: float = 0.0
    quality: str = "balanced"
    character: str = "neutral"

    telemetry: bool = False

    ddrk_extra: dict = field(default_factory=dict)
    frame_canvas: bool = False
    ddrk_profile: str = ""
    cache_text: bool = False
    auto_hint: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.base = family(self.base)

@dataclass
class Result:
    ok: bool = False
    reason: str = ""
    path: str = ""
    seconds: float = 0.0
    peak_vram: float = 0.0
    trace: list[str] = field(default_factory=list)
    applied: dict = field(default_factory=dict)

    def __bool__(self) -> bool:
        return self.ok

def sampler_name(human: str) -> str:
    """Map Civitai sampler names such as Euler a to ComfyUI identifiers."""
    key = (human or "").strip().lower()
    if not key:
        return DEFAULT_SAMPLER
    return SAMPLER_ALIASES.get(key, key.replace(" ", "_"))

def free_memory(*objects: Any) -> None:

    del objects
    gc.collect()
    try:
        import comfy.model_management as mm
        import torch
        mm.unload_all_models()
        mm.soft_empty_cache()
        if torch.cuda.is_available():
            torch.cuda.synchronize()
            torch.cuda.empty_cache()
    except Exception as fault:  # noqa: S110, BLE001
        quiet.warn(_log, "engine.free_memory: %s", fault)

        pass
    gc.collect()

class Engine:
    """Import ComfyUI only when a render needs it."""

    def __init__(self, comfy_root: str, models_root: ModelRoots,
                 out_dir: str | Path = "/tmp/ely",
                 log: Callable[[str], None] | None = None,
                 dynamic_vram: bool = False, locale: str = "en"):
        self.comfy_root = str(comfy_root)
        self.locale = locale
        self.model_roots = library_paths(models_root)
        self.models_root = self.model_roots[0] if self.model_roots else Path()
        self.out_dir = Path(out_dir)
        self.say = log or (lambda text: None)
        self._notes: list[str] = []
        self._comfy = None
        self.applied: dict = {}
        self._protected: tuple[Any, Any] | None = None
        self.dynamic_vram = dynamic_vram

    def _load_comfy(self):
        """Import ComfyUI as a library without starting a server."""
        if self._comfy is not None:
            return self._comfy
        import sys
        if self.comfy_root not in sys.path:
            sys.path.insert(0, self.comfy_root)
        import torch

        torch.backends.cuda.enable_flash_sdp(True)
        torch.backends.cuda.enable_mem_efficient_sdp(True)
        import comfy.model_management as mm
        import comfy.sample
        import comfy.sd
        import comfy.utils

        mm.vram_state = mm.VRAMState.LOW_VRAM
        if self.dynamic_vram:
            self._enable_dynamic_vram(mm)

        self._comfy = (comfy.sd, comfy.sample, comfy.utils, mm)
        return self._comfy

    def _enable_dynamic_vram(self, mm) -> None:

        try:
            import comfy.memory_management
            import comfy.model_patcher
            import comfy_aimdo.control

            from .budget import DYNAMIC_HEADROOM
            devices = mm.get_all_torch_devices()
            try:
                ready = comfy_aimdo.control.init_devices(
                    (d.index, DYNAMIC_HEADROOM) for d in devices)
            except TypeError:
                ready = comfy_aimdo.control.init_devices(d.index for d in devices)
            if not ready:
                self._notes.append("динамическая видеопамять: устройства не "
                                   "приняты, старый загрузчик")
                return
            comfy.model_patcher.CoreModelPatcher = \
                comfy.model_patcher.ModelPatcherDynamic
            comfy.memory_management.aimdo_enabled = True
            self._notes.append("динамическая видеопамять: включена")
            self.say("динамическая видеопамять включена")
        except Exception as error:                       # noqa: BLE001
            self._notes.append(f"динамическая видеопамять не включилась: "
                               f"{error}")

    def find_part(self, kind: str, needle: str) -> str:
        return find_weight(getattr(self, "model_roots", self.models_root), kind, needle)

    def comfy_version(self) -> str:
        """Read the engine version from comfyui_version.py."""
        for root in (getattr(self, "comfy_root", None), self.models_root.parent):
            if not root:
                continue
            text = ""
            try:
                text = (Path(root) / "comfyui_version.py").read_text(encoding="utf-8")
            except OSError:
                continue
            hit = re.search(r"__version__\s*=\s*[\"']([\d.]+)", text)
            if hit:
                return hit.group(1)
        return ""

    def _comfy_too_old(self, need: str) -> str:
        """Explain known incompatibilities between ComfyUI and this model family."""
        have = self.comfy_version()
        if not need or not have:
            return ""
        def key(v: str) -> tuple[int, ...]:
            return tuple(int(x) for x in v.split(".") if x.isdigit())
        if key(have) >= key(need):
            return ""
        return (f"нужен ComfyUI {need} или новее, а стоит {have} — эта версия "
                "не знает архитектуру модели и тип её энкодера")

    def parts_for(self, model_path: str, base: str) -> tuple[dict, str]:
        """Inspect bundled components and identify missing external dependencies."""

        blocked = workflow_only(model_path)
        if blocked:
            return {}, f"эта модель не рисуется одним вызовом. {blocked}"
        if not file_present(model_path):
            return {}, (f"файла модели нет на диске: {model_path} — его "
                        "перенесли или удалили; пересобери реестр "
                        "(ely images scan)")
        if base == qwen21.BASE:
            return qwen21.parts(model_path, self.comfy_root, self.model_roots)
        names = tensor_names(model_path)
        if not names:
            return {}, (f"заголовок {Path(model_path).name} не читается — "
                        "файл не safetensors или повреждён")
        inside = components(names)
        if "diffusion" not in inside:
            return {}, "это не модель, а часть: VAE или энкодер"
        if {"vae", "text"} <= inside:
            return {"whole": True}, ""
        recipe = FAMILY_PARTS.get(family(base)) or {}
        if recipe.get("unsupported"):
            return {}, f"{base}: {recipe['unsupported']}"
        old = self._comfy_too_old(recipe.get("comfy_min", ""))
        if old:
            return {}, f"{base}: {old}"

        need: dict[str, Any] = {"whole": False}
        if "vae" not in inside:
            found = self.find_part("vae", recipe.get("vae", ""))
            if not found:
                return {}, (f"для {base} нужен VAE «{recipe.get('vae', '?')}», "
                            f"а на диске его нет")
            need["vae"] = found
        if "text" not in inside:
            found = self.find_part("text_encoders", recipe.get("text", ""))
            if not found:
                return {}, (f"для {base} нужен энкодер «{recipe.get('text', '?')}», "
                            f"а на диске его нет")
            need["text"] = found
        return need, ""

    def check(self, request: Request, freeing_gb: float = 0.0) -> Verdict:

        from .worker import runtime_problem

        if problem := runtime_problem(self.comfy_root, self.locale):
            return Verdict(False, problem)
        need = {"модель": file_gb(request.model_path)}
        parts, why = self.parts_for(request.model_path, request.base)
        if why:
            return Verdict(False, why)
        if not parts.get("whole"):
            if parts.get("text"):
                need["энкодер"] = file_gb(parts["text"])
            if parts.get("vae"):
                need["VAE"] = file_gb(parts["vae"])

        return plan_phases(need, freeing_gb=freeing_gb, allow_swap=True)

    def generate(self, request: Request) -> Result:
        """Render the image to disk and return its path."""
        self.applied = {}
        self._notes.clear()
        result = Result()
        started = time.monotonic()
        parts, why = self.parts_for(request.model_path, request.base)
        if why:
            result.reason = why
            return result

        verdict = self.check(request, freeing_gb=request.freeing_gb)
        result.trace.append(verdict.reason)
        self.say(verdict.reason)
        if not verdict:
            result.reason = verdict.reason
            return result

        try:
            done = (self._whole(request, result, started) if parts.get("whole")
                    else self._split(request, parts, result, started))
            done.applied = dict(self.applied)
            done.trace.extend(n for n in self._notes
                              if n.startswith("динамическая"))
            return done
        except Exception as error:
            result.reason = f"{type(error).__name__}: {error}"

            result.trace.extend(self._notes)

            result.trace.extend(
                line.rstrip() for line in traceback.format_exc().splitlines()[-14:])
            self.say(result.reason)
            traceback.clear_frames(error.__traceback__)
            free_memory()
            return result

    def _make_latent(self, model, request: Request, vae=None):

        import torch

        from . import reference as ref

        _sd, _sample, _utils, mm = self._load_comfy()
        width, height = snap(request.width, request.height, model)
        self._protected = None
        if request.mask and request.edit:
            raise ValueError("Маска несовместима с правкой по инструкции")

        if request.edit and request.edit_latent is not None:

            latent: Any = request.edit_latent
            latent = latent.detach().clone()
            self.say(f"правка: стартуем от оригинала, латент {list(latent.shape)}")
            return latent.to(mm.intermediate_device()), None, 1.0

        if request.mask and (vae is None or not request.reference or request.hold
                             or request.guide_latent is not None):
            raise ValueError("Для маски нужен исходный образец и VAE без других режимов правки")

        if not request.reference or vae is None:
            spec = latent_spec(model)
            shape = latent_shape(model, width, height)
            self.say(f"латент {spec['name']}: {shape} для {width}×{height}")
            return torch.zeros(shape, device=mm.intermediate_device()), None, 1.0

        if request.hold and ref.clamp_denoise(request.denoise) >= 0.999:
            spec = latent_spec(model)
            shape = latent_shape(model, width, height)
            self.say(f"удержание {request.hold}: холст с нуля, "
                     f"латент {spec['name']} {shape}")
            return torch.zeros(shape, device=mm.intermediate_device()), None, 1.0

        cached = getattr(request, "guide_latent", None)
        if cached is not None:
            latent = cached.detach().clone()
            denoise = ref.clamp_denoise(request.denoise)
            self.say(f"образец уже в латенте {list(latent.shape)}, "
                     f"сила {denoise:.2f}")
            return latent, None, denoise

        step = max(1, latent_spec(model)["spacial"])
        if request.frame_canvas and not (request.edit or request.hold or request.mask or request.moss_control):
            pixels = ref.load_image(request.reference, spec_step=step, canvas=(width, height))
        else:
            pixels = ref.load_image(request.reference, spec_step=step)
        with torch.inference_mode():
            latent = vae.encode(pixels[:, :, :, :3])
        latent = latent.detach().clone()
        denoise = ref.clamp_denoise(request.denoise)
        self.say(f"образец {Path(request.reference).name}: латент "
                 f"{list(latent.shape)}, сила {denoise:.2f} — "
                 f"{ref.describe(denoise)}")

        mask = None
        if request.mask:
            mask, self._protected = ref.inpaint_inputs(request.mask, pixels)
            self.say("инпейнт: меняю только под маской")
        return latent, mask, denoise

    def _with_flow_shift(self, model, request: Request):

        shift = float(getattr(request, "flow_shift", 0.0) or 0.0)
        if shift <= 0:
            return model
        try:
            import comfy_extras.nodes_model_advanced as advanced
        except Exception as error:                       # noqa: BLE001
            self.say(f"сдвиг не применён: узел не найден ({error})")
            return model
        node = getattr(advanced, "ModelSamplingAuraFlow", None)
        if node is None:
            self.say("сдвиг не применён: ModelSamplingAuraFlow отсутствует")
            return model
        try:
            patched = node().patch(model, shift)[0]
        except Exception as error:                       # noqa: BLE001

            self.say(f"сдвиг {shift} не применился: {error}")
            return model
        self.say(f"сдвиг расписания: {shift}")
        return patched

    def _encode_reference(self, model, request: Request, vae):
        """Encode the reference with the same VAE used for decoding."""
        import torch

        from . import reference as ref

        step = max(1, latent_spec(model)["spacial"])
        pixels = ref.load_image(request.reference, spec_step=step)
        with torch.inference_mode():
            latent = vae.encode(pixels[:, :, :, :3])
        return latent.detach().clone()

    def _sample(self, model, positive, negative, request: Request, vae=None):
        """Prepare noise, steps and latents for both rendering paths."""
        comfy_sd, comfy_sample, _utils, mm = self._load_comfy()

        self.applied = {}
        if request.ddrk_profile and request.sampler_engine != "ddrk":
            raise ValueError("Профиль DDRK несовместим с другим сэмплером")
        if request.hold and request.reference and vae is not None \
                and not request.moss_control:
            from . import hold, ipadapter

            request.guide_latent = self._encode_reference(model, request, vae)

            adapted = None
            if request.hold == "character":
                from . import reference as ref_mod
                adapted = ipadapter.apply(
                    model, ref_mod.load_image(request.reference),
                    float(request.hold_strength or 0), self.comfy_root,
                    self.say)
            guided = adapted if adapted is not None else hold.attach(
                model, request.guide_latent, request.hold,
                request.hold_strength)
            if guided is None:
                self.say("удержание не повесилось: у модели нет крюка семплера")
            else:
                model = guided
                self.say(f"удержание {request.hold}: образец ведёт каждый шаг")
        latent, mask, denoise = self._make_latent(model, request, vae)
        steps = request.steps or 25
        cfg = request.cfg if request.cfg else 7.0

        if request.sampler_engine == "ddrk":
            samples = self._sample_ddrk(model, latent, positive,
                                        negative, steps, cfg, request,
                                        denoise=denoise, mask=mask)
            if samples is not None:
                self._last_sampler = "DDRK"
                return samples

            self._last_sampler = "обычный (DDRK не сработал)"
        else:
            self._last_sampler = "обычный"
            model = self._with_flow_shift(model, request)

            if getattr(request, "flow_shift", 0.0) > 0:
                self.say("осторожно: обычный сэмплер на потоковой модели "
                         "давал чистый шум в замерах. Для Qwen, Flux и "
                         "Krea 2 рабочий путь — DDRK")

        options = {}
        if request.base == qwen21.BASE:
            import torch
            options["sigmas"] = torch.tensor(qwen21.SIGMAS, device=model.load_device)
        # Unified already generates noise from the seed. Only the fallback
        # to the standard ComfyUI sampler needs a second tensor.
        noise = comfy_sample.prepare_noise(latent, request.seed)
        samples = comfy_sample.sample(
            model, noise, steps, cfg, sampler_name(request.sampler),
            request.scheduler or DEFAULT_SCHEDULER,
            positive, negative, latent,

            denoise=denoise, disable_noise=False, start_step=None,
            last_step=None, force_full_denoise=False, noise_mask=mask,
            callback=None, disable_pbar=True, seed=request.seed, **options)
        self.applied.update(sampler_engine="comfy", sampler=sampler_name(request.sampler),
                            scheduler="qwen21" if options else request.scheduler or DEFAULT_SCHEDULER,
                            steps=steps, cfg=cfg, denoise=denoise)
        return samples.detach().clone().cpu()

    def _sample_ddrk(self, model, latent, positive, negative,
                     steps: int, cfg: float, request: Request,
                     denoise: float = 1.0, mask=None):

        from . import ddrk

        if request.ddrk_profile:
            samples, note, self.applied = ddrk.sample_profile(
                self.comfy_root, request, model, positive, negative, latent, denoise, mask)
            self.say(note)
            return samples.detach().clone().cpu()
        extra = dict(getattr(request, "ddrk_extra", None) or {})
        samples, note = ddrk.sample(
            self.comfy_root, model, positive, negative, latent,
            seed=request.seed, steps=steps, cfg=cfg,
            quality=request.quality, character=request.character,
            denoise=denoise, noise_mask=mask,

            prompt=request.prompt,
            telemetry=bool(getattr(request, "telemetry", False)),
            tag=f"seed{request.seed}",

            base=request.base,
            extra=extra, applied=self.applied)
        if samples is None:
            # A fallback would mislabel the solver in the ablation CSV.
            # Keep the fallback available for ordinary requests.
            if extra:
                raise RuntimeError(note)
            self.applied = {"fallback": note}
            self.say(f"{note} — рисую обычным сэмплером")
            return None
        self.say(note)
        return samples.detach().clone().cpu()

    def _free_path(self, name: str) -> Path:
        path = self.out_dir / name
        stem, suffix = path.stem, path.suffix
        numbers = count(2)
        while os.path.lexists(path) or os.path.lexists(path.with_suffix(".json")):
            path = self.out_dir / f"{stem}-{next(numbers)}{suffix}"
        return path

    def _decode(self, vae, samples, name: str) -> str:
        """Decode the latent into pixels and save the resulting file."""
        import numpy as np
        import torch
        from PIL import Image

        with torch.inference_mode():
            image = vae.decode(samples)
        tensor = image.detach().cpu()

        while tensor.ndim > 3:
            tensor = tensor[0]
        self.out_dir.mkdir(parents=True, exist_ok=True)
        array = np.clip(tensor.numpy() * 255.0, 0, 255).astype(np.uint8)
        if self._protected is not None:
            original, alpha = self._protected
            self._protected = None
            with Image.fromarray(array) as output:
                if output.size != original.size:
                    raise ValueError("Размер результата не совпадает с холстом маски")
                array = np.asarray(Image.composite(output.convert("RGB"), original, alpha))
        self.applied.update(width=int(array.shape[1]), height=int(array.shape[0]))
        with Image.fromarray(array) as frame:
            while True:
                path = self._free_path(name)
                try:
                    stream = path.open("xb")
                except FileExistsError:
                    continue
                try:
                    with stream:
                        frame.save(stream, format="PNG")
                except BaseException:
                    path.unlink(missing_ok=True)
                    raise
                break

        from .quality import looks_broken
        broken, why = looks_broken(array)
        self.say(("картинка испорчена: " if broken else "картинка: ") + why)
        self._last_quality = (broken, why)
        return str(path)

    def apply_loras(self, model, clip, request: Request):

        if not request.loras:
            return model, clip, []
        comfy_sd, _sample, comfy_utils, _mm = self._load_comfy()
        notes: list[str] = []
        def counts(m, c):
            return [sum(len(v) for v in getattr(getattr(p, "patcher", p), "patches", {}).values())
                    for p in (m, c)]
        for name, weight in request.loras:
            path = request.lora_files.get(name) or self.find_part("loras", name) or name
            if not Path(path).exists():
                notes.append(f"LoRA «{name}» не найдена на диске")
                continue
            try:
                weights = comfy_utils.load_torch_file(path, safe_load=True)
                before = counts(model, clip)
                model, clip = comfy_sd.load_lora_for_models(
                    model, clip, weights, weight, weight)

                added = [n - old for n, old in zip(counts(model, clip), before, strict=True)]
                applied = "; ".join(f"{phase}: {n} патчей" for phase, n, obj in
                                    zip(("модель", "энкодер"), added, (model, clip), strict=True)
                                    if obj is not None)
                notes.append(f"{Path(path).name} · вес {weight} · {applied}")
                self.say(notes[-1])
            except Exception as error:

                notes.append(f"LoRA «{name}» не наложилась: {type(error).__name__}")
                self.say(notes[-1])
        return model, clip, notes

    def _vram(self, where: str) -> None:

        try:
            import torch
            if not torch.cuda.is_available():
                return
            used = torch.cuda.memory_allocated() / 2**30
            reserved = torch.cuda.memory_reserved() / 2**30
            free, total = torch.cuda.mem_get_info()
            line = (f"карта [{where}]: занято {used:.2f} ГБ, "
                    f"зарезервировано {reserved:.2f}, "
                    f"свободно {free / 2**30:.2f} из {total / 2**30:.2f}")
            self.say(line)

            self._notes.append(line)
        except Exception as error:                       # noqa: BLE001

            self._notes.append(f"замер видеопамяти не удался: {error}")
            return

    def _text_on_cpu(self, size_gb: float) -> bool:

        return size_gb >= TEXT_ON_CPU_GB

    @contextlib.contextmanager
    def _cpu_text_encoder(self, clip, size_gb: float):

        if not self._text_on_cpu(size_gb):
            yield
            return

        import comfy.model_management as mm
        import torch

        patcher = getattr(clip, "patcher", None)
        if patcher is None:

            yield
            return

        old_load_device = getattr(patcher, "load_device", None)
        old_offload_device = getattr(patcher, "offload_device", None)

        cpu = torch.device("cpu")

        try:

            try:
                mm.unload_model_clones(patcher)
            except Exception as fault:  # noqa: S110, BLE001
                quiet.warn(_log, "engine._cpu_text_encoder: %s", fault)

                pass

            patcher.load_device = cpu
            patcher.offload_device = cpu

            cond_model = getattr(clip, "cond_stage_model", None)
            if cond_model is not None:
                try:
                    cond_model.to(cpu)
                except Exception as error:
                    self._notes.append(
                        f"перенос text encoder на CPU через .to(cpu) не удался: "
                        f"{type(error).__name__}: {error}"
                    )

                try:
                    cond_model.set_clip_options({"execution_device": cpu})
                except Exception as error:               # noqa: BLE001

                    self.say(f"execution_device не проставился: {error}")

                try:
                    for module in cond_model.modules():
                        if hasattr(module, "execution_device"):
                            module.execution_device = cpu
                except Exception as error:               # noqa: BLE001
                    self.say(f"вложенные модули не переключены: {error}")

            actual_device = "unknown"
            try:
                model_name: Any = cond_model
                first_param = next(model_name.parameters())
                actual_device = str(first_param.device)
            except Exception as error:                   # noqa: BLE001

                actual_device = f"не определилось ({error})"

            cuda_alloc = 0.0
            if torch.cuda.is_available():
                try:
                    cuda_alloc = torch.cuda.memory_allocated() / (1024 ** 3)
                except Exception as fault:  # noqa: S110, BLE001
                    quiet.warn(_log, "engine._cpu_text_encoder: %s", fault)

                    pass

            self.say(
                f"энкодер {size_gb:.1f} ГБ — ПРИНУДИТЕЛЬНО на CPU: "
                f"param_device={actual_device}, CUDA allocated={cuda_alloc:.2f} ГБ"
            )
            self._notes.append(
                f"text encoder CPU: param_device={actual_device}, "
                f"patcher.load_device={patcher.load_device}, "
                f"CUDA allocated={cuda_alloc:.2f} ГБ"
            )

            old_vram_state = mm.vram_state
            mm.vram_state = mm.VRAMState.LOW_VRAM
            try:
                yield
            finally:
                mm.vram_state = old_vram_state

        finally:

            try:
                mm.unload_model_clones(patcher)
            except Exception as fault:  # noqa: S110, BLE001
                quiet.warn(_log, "engine._cpu_text_encoder: %s", fault)

                pass

            patcher.load_device = old_load_device
            patcher.offload_device = old_offload_device

    def _whole(self, request: Request, result: Result, started: float) -> Result:
        """Keep the text encoder dtype from the weights. Forcing FP16 doubles FP8 memory use."""

        try:
            self._render_checkpoint(replace(request), result)
        except Exception as error:
            traceback.clear_frames(error.__traceback__)
            raise
        finally:
            free_memory()
        result.ok = True
        result.seconds = time.monotonic() - started
        broken, why = getattr(self, "_last_quality", (False, ""))
        result.reason = "готово"
        if broken:

            result.reason = "готово, но картинка похожа на брак"
            result.trace.append(why)
        return result

    def _render_checkpoint(self, request: Request, result: Result) -> None:
        """Keep weights, latents and encoder references local to this call."""
        comfy_sd, _sample, _utils, _mm = self._load_comfy()
        self.say("сборка «всё в одном», грузим одним вызовом")
        model, clip, vae, _ = comfy_sd.load_checkpoint_guess_config(
            request.model_path, output_vae=True, output_clip=True)
        self._vram("после загрузки чекпоинта")
        model, clip, notes = self.apply_loras(model, clip, request)
        result.trace.extend(notes)
        self._vram("после LoRA, перед кодированием текста")

        with self._cpu_text_encoder(
            clip, file_gb(request.model_path) * 0.3
        ):
            positive = clip.encode_from_tokens_scheduled(
                clip.tokenize(request.prompt))
            negative = clip.encode_from_tokens_scheduled(
                clip.tokenize(request.negative))

            if request.edit and request.reference:

                from . import edit as edit_mod
                from . import reference as ref

                pixels = ref.load_image(request.reference)
                positive, request.edit_latent = edit_mod.build(
                    clip, vae, request.prompt, pixels, say=self.say)

        positive = _to_cpu(positive)
        negative = _to_cpu(negative)
        self._vram("после кодирования текста")
        samples = self._sample(model, positive, negative, request, vae=vae)
        result.path = self._decode(vae, samples, f"imagine-{request.seed}.png")

    def _phase(self, result: Result, what: str, since: float) -> float:
        """Record the duration of a phase and return the next starting timestamp."""
        now = time.monotonic()
        line = f"время: {what} {now - since:.1f} с"
        result.trace.append(line)
        self.say(line)
        return now

    def _load_split_vae(self, request: Request, parts: dict,
                        comfy_sd, comfy_utils):
        """Load an external VAE or extract the one in the checkpoint."""
        vae_path = parts.get("vae")

        if vae_path:
            self.say(f"загружаем внешний VAE: {vae_path}")
            return comfy_sd.VAE(
                sd=comfy_utils.load_torch_file(vae_path)
            )

        self.say("VAE встроен в checkpoint — извлекаем штатным загрузчиком")

        _model, _clip, vae, _clipvision = (
            comfy_sd.load_checkpoint_guess_config(
                request.model_path,
                output_vae=True,
                output_clip=False,
                output_clipvision=False,
                output_model=False,
            )
        )

        if vae is None:
            raise RuntimeError(
                f"ComfyUI не смог извлечь VAE из {request.model_path}"
            )

        return vae

    def _load_split_clip(self, request: Request, parts: dict, comfy_sd):
        """Load only the encoder, even if it shares a file with the model."""
        text_path = parts.get("text")
        if not text_path:
            self.say("фаза 1 — встроенный энкодер")
            _, clip, _, _ = comfy_sd.load_checkpoint_guess_config(
                request.model_path, output_model=False, output_vae=False,
                output_clip=True, output_clipvision=False)
            if clip is None:
                raise RuntimeError(
                    f"ComfyUI не смог извлечь энкодер из {request.model_path}")
            return clip

        from comfy.sd import CLIPType

        self.say(f"фаза 1 — энкодер {file_gb(text_path):.1f} ГБ")
        clip_type = clip_type_for(request.base, CLIPType)
        if request.base == qwen21.BASE:
            import torch
            cpu = torch.device("cpu")
            return comfy_sd.load_clip(ckpt_paths=[text_path], clip_type=clip_type,
                                      model_options={"load_device": cpu, "offload_device": cpu})
        return comfy_sd.load_clip(ckpt_paths=[text_path], clip_type=clip_type)

    def _split(self, request: Request, parts: dict, result: Result,
               started: float) -> Result:

        is_qwen21 = request.base == qwen21.BASE
        from . import edit as edit_mod
        moss_edit = bool(request.edit and request.reference
                         and edit_mod.is_moss(request.base))
        if request.edit and request.reference and not moss_edit and not is_qwen21:

            result.reason = ("правка по указанию требует цельной модели; "
                             "эта разложена на части")
            return result
        request = replace(request)
        comfy_sd, _sample, comfy_utils, _mm = self._load_comfy()

        mark = time.monotonic()
        from .conditioning import TextCache

        cache = TextCache(self, request, parts.get("text"), request.base)
        if cache.hits:
            result.trace.append("кэш энкодера: " + ", ".join(cache.hits))
        clip = None
        if len(cache.hits) < 2:
            clip = self._load_split_clip(request, parts, comfy_sd)
            mark = self._phase(result, "загрузка энкодера", mark)

            _none, clip, notes = self.apply_loras(None, clip, request)
            result.trace.extend(notes)
        vae = None
        if is_qwen21:
            if request.edit or request.style_refs:
                vae = self._load_split_vae(request, parts, comfy_sd, comfy_utils)
            positive, negative = qwen21.encode(clip, request, vae)
        else:
            if request.style_refs:
                from . import reference as ref
                from . import style_ref
                positive = style_ref.encode(
                    clip, request.prompt, [ref.load_image(p) for p in request.style_refs],
                    request.base, request.style_strength)
                self.say(f"образец манеры: {len(request.style_refs)} в энкодере "
                         f"({style_ref.family(request.base) or 'не видит картинок'})")
            else:
                positive = cache.encode(clip, request, "prompt")
            negative = cache.encode(clip, request, "negative")
        positive, negative = _to_cpu(positive), _to_cpu(negative)
        mark = self._phase(result, "кодирование текста", mark)

        del clip
        free_memory()

        if request.moss_control and request.reference:

            from . import moss_control
            from . import reference as ref
            _lora, moge = moss_control.parts(self.model_roots)
            pixels = ref.load_image(request.reference)
            request.width, request.height = moss_control.size_for(
                int(pixels.shape[2]), int(pixels.shape[1]))
            request.control_image = moss_control.geometry_map(
                moge, pixels, request.width, request.height,
                request.moss_control, self.say)
            del pixels
            mark = self._phase(result, "геометрия MoGe", mark)

        guard = afford_ram(file_gb(request.model_path), "модель",
                           allow_swap=True)
        result.trace.append(guard.reason)
        if not guard:
            del vae, positive, negative, request
            free_memory()
            result.reason = guard.reason
            return result
        self.say(f"фаза 2 — модель {file_gb(request.model_path):.1f} ГБ")
        mark = time.monotonic()
        model = (qwen21.load_model(request.model_path) if is_qwen21
                 else comfy_sd.load_diffusion_model(request.model_path))
        mark = self._phase(result, "загрузка модели", mark)

        model, _none, _notes = self.apply_loras(model, None, request)
        result.trace.extend(_notes)

        if request.reference and vae is None:
            self.say("образец задан — VAE нужен раньше обычного")
            vae = self._load_split_vae(
                request, parts, comfy_sd, comfy_utils
            )
        if request.control_image is not None and vae is not None:
            from . import moss_control
            strength = float(request.hold_strength or 0) or 1.0
            positive, negative = moss_control.attach(
                positive, negative, vae, request.control_image,
                strength=max(0.0, min(1.5, strength)))
            self.say(f"MOSS: компоновка держится адаптером ({request.moss_control}), "
                     f"сила {strength:.2f}")
        if moss_edit and vae is not None:
            from . import reference as ref
            source = ref.load_image(request.reference)
            pixels = edit_mod.moss_image(source, comfy_utils)
            small = edit_mod.moss_image(source, comfy_utils, edit_mod.MOSS_REF_AREA)
            ref_latent = vae.encode(small)
            positive, negative = edit_mod.moss_attach(positive, negative, ref_latent)

            request.edit_latent = vae.encode(pixels)
            request.height, request.width = int(pixels.shape[1]), int(pixels.shape[2])
            del source, pixels, small, ref_latent
            self.say(f"правка MOSS: оригинал {request.width}×{request.height} "
                     "в обусловливании, CFG {:.1f}".format(request.cfg))
        samples = self._sample(model, positive, negative, request, vae=vae)
        if cache.keys:
            self.applied.update(text_threads=cache.threads, text_cache=list(cache.hits))
        mark = self._phase(result, "сэмплинг", mark)

        del positive, negative
        request.edit_latent = request.guide_latent = request.control_image = None
        del model
        free_memory()

        if vae is None:
            vae = self._load_split_vae(
                request, parts, comfy_sd, comfy_utils
            )

        result.path = self._decode(
            vae, samples, f"imagine-{request.seed}.png"
        )
        self._phase(result, "VAE и запись", mark)
        del vae, samples
        free_memory()

        result.ok = True
        result.seconds = time.monotonic() - started
        broken, why = getattr(self, "_last_quality", (False, ""))

        result.trace.append(f"сэмплер: {getattr(self, '_last_sampler', '?')}")
        result.trace.append(f"размер: {self.applied.get('width', request.width)}×"
                            f"{self.applied.get('height', request.height)}")
        result.reason = "готово, но картинка похожа на брак" if broken else "готово"
        if broken:
            result.trace.append(why)
        return result

_CLIP_TYPES = {qwen21.BASE: "QWEN_IMAGE", "Krea 2": "KREA2", "Anima": "ANIMA", "Qwen": "QWEN_IMAGE",
               "Flux.2 Klein 9B": "FLUX2", "MOSS Image": "MOSS_IMAGE"}

_BY_ENCODER = {"Anima"}

def clip_type_for(base: str, clip_types):
    """Resolve the ComfyUI CLIPType for a model family."""
    base = family(base)
    wanted = _CLIP_TYPES.get(base, "STABLE_DIFFUSION")
    found = getattr(clip_types, wanted, None)
    if found is None and base in _BY_ENCODER:
        found = getattr(clip_types, "STABLE_DIFFUSION", None)
    if found is None:

        raise RuntimeError(f"этот ComfyUI не знает тип энкодера {wanted} — обнови ComfyUI")
    return found

def _to_cpu(conditioning):

    out = []
    for item in conditioning:
        tensor = item[0].cpu() if hasattr(item[0], "cpu") else item[0]
        extra = {key: (value.cpu() if hasattr(value, "cpu") else value)
                 for key, value in (item[1] or {}).items()}
        out.append([tensor, extra])
    return out

from ely.core.vram import (
    VramLoan,  # noqa: F401 - Retain the previous public Imagine import
)
