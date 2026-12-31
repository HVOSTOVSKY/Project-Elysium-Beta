"""Release GPU memory temporarily for demanding generation jobs."""
from __future__ import annotations

import time
from collections.abc import Callable


def managed_models(models, *, active_only=True):
    """Only a local supervisor can lend memory. Legacy local adapters have no selector."""
    controls = getattr(models, "local_controls", None)
    if callable(controls):
        if not controls():
            return None
        if active_only and not (getattr(models, "current", "") or getattr(models, "proc", None)):
            return None
    return models


class VramLoan:


    def __init__(self, models, log: Callable[[str], None] | None = None, *,
                 required: bool = False, retry_seconds: float = 60.0):
        self.models = models
        self.say = log or (lambda text: None)
        self.required = required
        self.retry_seconds = retry_seconds
        self.profile = ""
        self.taken = False
        self.restore_error = ""

    def take(self) -> str:
        if self.taken or managed_models(self.models) is None:
            return ""
        self.restore_error = ""
        self.profile = self._profile()
        deadline = time.monotonic() + self.retry_seconds
        while True:
            try:
                if hasattr(self.models, "release_vram"):
                    answer = self.models.release_vram()
                else:
                    answer = self.models.model_stop()
                alive = getattr(self.models, "alive", None)
                if str(answer).startswith(("ОШИБКА", "llama-server не умер")) or (
                    callable(alive) and alive()
                ):
                    raise RuntimeError(f"модель осталась в памяти — {answer}")
                self.taken = True
                self.say(f"видеопамять уступлена: {answer}")
                return str(answer)
            except Exception as error:
                if not self.required:
                    self.say(f"выгрузить модель не вышло: {error}")
                    return ""

                if time.monotonic() >= deadline:
                    raise RuntimeError(f"не удалось освободить видеопамять: {error}") from error
                time.sleep(min(2, max(0, deadline - time.monotonic())))

    def _profile(self) -> str:


        value = str(getattr(self.models, "current", "") or "")
        if value:
            return value
        for name in ("expected_profile", "default_profile"):
            fn = getattr(self.models, name, None)
            if callable(fn):
                try:
                    value = str(fn() or "")
                except Exception as error:               # noqa: BLE001
                    self.say(f"профиль для возврата ({name}) не узнан: {error}")
                    continue
                if value:
                    return value
        return ""

    def give_back(self) -> str:
        if not self.taken:
            return ""
        if not self.profile:
            self.taken = False
            self.restore_error = "неизвестен профиль для возврата"
            self.say("ВЕРНУТЬ МОДЕЛЬ НЕЧЕГО: профиль не известен — подними "
                     "вручную: /menu → Модель")
            return ""
        self.taken = False
        try:
            answer = self.models.model_start(self.profile)
            if str(answer).startswith(("ОШИБКА", "ОТМЕНЕНО", "нет профиля")):
                raise RuntimeError(str(answer))
            self.say(f"языковая модель возвращена: {answer}")
            return str(answer)
        except Exception as error:
            self.restore_error = str(error) or type(error).__name__
            self.say(f"ВЕРНУТЬ МОДЕЛЬ НЕ ВЫШЛО: {error}. "
                     f"Подними вручную: ely models start {self.profile}")
            return ""

    def __enter__(self) -> VramLoan:
        self.take()
        return self

    def __exit__(self, *exc) -> None:
        self.give_back()
