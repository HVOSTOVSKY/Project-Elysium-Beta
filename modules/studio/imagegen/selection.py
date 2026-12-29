"""Resolve explicit selections, user requests and saved bundles."""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from ely.core.scope import current_role

from . import auto, glossary, intent
from .auto import pick_loras, pick_model
from .choose import split_loras

if TYPE_CHECKING:
    from .bundles import ImageBundles
    from .registry import Registry

class SelectionMixin:

    log: logging.Logger
    registry: Registry

    if TYPE_CHECKING:
        def _scope(self) -> str: ...
        def _bundle_store(self) -> ImageBundles | None: ...
        def _setting(self, key: str, default: str) -> str: ...
        def _allow_nsfw(self, scope: str = "") -> bool: ...
        def _models_service(self) -> object | None: ...
        def _llama_holds(self, models: object | None) -> float: ...
        def human_named_model(self, scope: str = "", prompt: str = "") -> str: ...
        def asked_text(self, scope: str = "") -> str: ...

    def _active_chat_bundle(self) -> dict:

        if current_role() != "admin" or self._scope() == "will:art":
            return {}
        bundles = self._bundle_store()
        return bundles.active() if bundles else {}

    def _chosen_model(self, asked: str = "", prompt: str = "") -> tuple[str, bool]:

        from .studio import EXACT_MODEL
        if EXACT_MODEL.get():
            return EXACT_MODEL.get(), False
        spoken = self.human_named_model(prompt=prompt)
        if spoken:
            self.log.info("человек назвал модель «%s» — она важнее меню", spoken)
            return spoken, False
        asked_name = (asked or "").strip()
        chosen = str(self._active_chat_bundle().get("model") or self._setting("draw_model", "")).strip()

        if not chosen and not asked_name:
            chosen = getattr(self, "default_checkpoint", "")
        # An empty setting inherits the global choice. Explicit Auto overrides it.
        if chosen.lower() in ("авто", "auto"):
            chosen = ""

        if asked_name.lower() in ("авто", "auto"):
            asked_name = ""
        if not asked_name:
            if chosen:
                return chosen, False

            picked = pick_model(self.registry, prompt,
                                allow_nsfw=self._allow_nsfw(self._scope()),

                                freeing_gb=self._llama_holds(
                                    self._models_service()))
            if picked is not None:
                name = picked.title or picked.name
                self.log.info("авто: под «%s» беру «%s» [%s]",
                              prompt[:40], name, picked.base or "?")
                return name, False
            models = self.registry.models()

            free = auto.free_ram_gb() + self._llama_holds(
                self._models_service())
            spare = auto.general_fitting(self.registry, free,
                                         allow_nsfw=self._allow_nsfw(
                                             self._scope()))
            if spare is None:
                fallback = (models[0].title or models[0].name) if models else ""
                self.log.warning("авто: ничего не подобралось и ничто не "
                                 "влезает в %.1f ГБ, беру %s", free, fallback)
            else:
                fallback = spare.title or spare.name
                self.log.info("авто: по задаче не угадали, беру подходящую "
                              "по памяти: %s (%.1f ГБ при %.1f свободных)",
                              fallback, float(spare.size_gb or 0), free)
            return fallback, False
        if chosen and asked_name.lower() != chosen.lower():
            self.log.info("агент назвал модель «%s», но в меню выбрана «%s» "
                          "— беру из меню", asked_name, chosen)
            return chosen, True
        return asked_name, False

    def _bundle_loras_for(self, model: str, raw: str, gm_frame: bool) -> list[str] | None:
        from .studio import EXACT_MODEL

        if gm_frame or EXACT_MODEL.get():
            return None
        active = self._active_chat_bundle()
        if not active:
            return None
        if active.get("model") != model:
            from .choose import _find

            entry = _find(self.registry, model, ("checkpoints", "diffusion_models"))
            if entry is None or entry.name != active.get("model"):
                return None

        return [f"{r['name']}:{r['weight']:g}" for r in active.get("loras", [])]

    def _selected_loras(self, model: str, raw: str, gm_frame: bool,
                        prompt: str, allow: bool) -> list[str]:
        from .studio import EXACT_LORAS

        selected = self._bundle_loras_for(model, raw, gm_frame)
        names = split_loras(raw, self.registry) if selected is None else selected
        if not names and selected is None and not gm_frame and not EXACT_LORAS.get():

            from .choose import _find
            entry = _find(self.registry, model, ("checkpoints", "diffusion_models"))

            words = intent.human_words(self.asked_text(self._scope()))
            wants_adult = glossary.is_adult(f"{words}\n{prompt}")

            names = pick_loras(self.registry, entry, words or prompt,
                               allow_nsfw=allow, adult=wants_adult)
            if names:
                self.log.info("авто: подключаю LoRA %s", ", ".join(names))
        return names

    def _edit_recipe(self, recipe, model_name, allow):

        from . import edit as edit_mod
        from .choose import plan

        if not edit_mod.supported(recipe.base if recipe.model else ""):
            able = [e for e in self.registry.models()
                    if edit_mod.supported(e.base)
                    and (allow or not e.nsfw)]
            if not able:
                return None, ("править нечем: в реестре нет модели, умеющей "
                        "правку по указанию. Это умеет Qwen Image Edit — "
                        "положи её в папку моделей и нажми «Проверить "
                        "папки моделей».")
            swap = able[0].title or able[0].name
            self.log.info("правка: «%s» не умеет, беру «%s»",
                          model_name, swap)
            model_name = swap
            names = []
            recipe = plan(self.registry, model_name, names,
                          allow_nsfw=allow)
        return recipe, ""
