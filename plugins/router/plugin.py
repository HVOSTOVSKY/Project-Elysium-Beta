"""Route requests to the selected model."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from ely.core.scope import current_scope
from ely.kernel import Context, Manifest, Plugin, Risk, hook, tool
from ely.kernel.config import configured_profile

if TYPE_CHECKING:
    from ely.app import App

PRECISE_PATTERNS: list[tuple[str, float, str]] = [
    (r"```", 2.0, "блок кода"),
    (r"\b(traceback|exception|stacktrace|segfault|panic:)\b", 2.0, "трассировка"),
    (r"(^|\s)/[\w./-]+\.\w{1,5}\b", 1.2, "путь к файлу"),
    (r"\.(py|js|ts|go|rs|c|cpp|h|java|sh|sql|toml|yaml|json)\b", 1.2, "имя файла"),
    (r"\b(код|функци|класс|метод|модул|скрипт|библиотек)\w*", 1.0, "код"),
    (r"\b(баг|ошибк|падает|упал|краш|не работает|сломал|почини|дебаг)\w*", 1.3, "поломка"),
    (r"\b(рефактор|оптимизир|ускор|профилир|тест|покрыт)\w*", 1.0, "инженерия"),
    (r"\b(посчитай|вычисли|сколько будет|подсчитай)\w*", 1.3, "расчёт"),
    (r"\b(формул|уравнени|алгоритм|производн|интеграл|матриц)\w*", 1.2, "математика"),
    (r"\d+\s*%|\b\d+[.,]\d+\b|\b\d{3,}\b", 0.8, "конкретные числа"),
    (r"\b(проанализируй|разбер|сравни|доказ|обоснуй|аудит)\w*", 1.0, "анализ"),
    (r"\b(регуляр|regex|sql|запрос к базе|миграци)\w*", 1.2, "точный синтаксис"),
    (r"\b(def |class |import |SELECT |function |const |async )", 1.5, "синтаксис кода"),
    (r"\b(git|docker|systemd|nginx|kubernetes|ffmpeg|cmake)\b", 0.8, "инструменты"),
    (r"\b(медленн|тормоз|производительн|нагрузк|утечк\w+ памяти|таймаут|"
     r"занимает \d|выполняется \d)\w*", 1.0, "производительность"),
    (r"\b(стоит ли|что лучше|как лучше|объясни почему|в ч[её]м разница|"
     r"взвесь|выбрать между|составь план|план действий)\b", 2.2,
     "нужно рассуждение"),
    (r"\b(письмо|статья|публикаци|доклад|официальн|для клиентов)\w*", 2.1,
     "текст для других"),
    (r"\bплан\b", 2.1, "нужен план"),

    (r"\b(сверстай|вёрстк|верстк|макет|лендинг|интерфейс|прототип|"
     r"дизайн\w* (?:сайт|экран|страниц|приложени)|ui|ux|компонент)\w*", 1.6,
     "дизайн и вёрстка"),
    (r"\b(напиши|сделай|допиши|реализуй|добавь)\b[^.!?]{0,40}"
     r"(программ|код|функци|скрипт|плагин|модул|бот|сервис|api)\w*", 2.0,
     "написать код"),
]

CHAT_PATTERNS: list[tuple[str, float, str]] = [
    (r"^(привет|здаров|хай|доброе утро|добрый (день|вечер))", 2.0, "приветствие"),
    (r"\b(как дела|как ты|что нового|скучал|соскучил)\w*", 2.0, "болтовня"),
    (r"\b(спасибо|благодар|отлично|круто|класс|ага|понял|ок)\b", 1.0, "реакция"),
    (r"\b(думаешь|считаешь|мнени|нравится|чувству)\w*", 1.2, "мнение"),
    (r"\b(расскажи про|что такое|кто такой|почему люди)\b", 0.8, "любопытство"),
]

AFFIRM = re.compile(r"^\s*(да|ага|давай|переключ|валяй|ок|окей|yes|go)\b", re.I)
DECLINE = re.compile(r"^\s*(нет|не надо|не нужно|потом|остав|no)\b", re.I)

@dataclass
class RouteState:
    precise_left: int = 0
    pinned: bool = False
    last_swap: float = 0.0
    pressure_told: bool = False

@dataclass
class Decision:
    profile: str
    score: float
    reasons: list[str] = field(default_factory=list)

    def explain(self) -> str:
        return ", ".join(self.reasons[:4]) or "нет явных признаков"

class RouterPlugin(Plugin):
    manifest = Manifest(name="router", version="0.1.0",
                        provides=["hook:turn.start", "tool:model_route", "tool:delegate_to_coder"])

    def setup(self, ctx: Context) -> None:
        self.ctx = ctx
        self.log = ctx.log

        self.app: App | None = None
        raw = getattr(ctx.cfg, "router", None) or {}
        self.enabled = raw.get("enabled", True)
        configured = list(getattr(ctx.cfg, "profiles", {}) or {})

        first = configured[0] if configured else ""
        last = configured[-1] if configured else ""

        def pick(key: str, fallback: str) -> str:
            asked = raw.get(key, "")
            if resolved := configured_profile(asked, configured):
                return resolved

            if asked:
                self.log.warning(
                    "router.%s указывает на профиль «%s», которого нет; "
                    "беру «%s». Настроены: %s",
                    key, asked, fallback, ", ".join(configured) or "ни одного")
            return fallback

        self.chat_profile = pick("chat_profile", first)
        self.precise_profile = pick("precise_profile", last or first)
        self.long_chat_profile = pick("long_chat_profile", self.chat_profile)
        self.long_precise_profile = pick("long_precise_profile",
                                         self.precise_profile)
        short = (getattr(ctx.cfg, "profiles", {}) or {}).get(self.chat_profile)
        self.short_context = int(raw.get(
            "short_context_tokens", getattr(short, "ctx", 40960)))
        self.mode = raw.get("mode", "preset")
        if hasattr(getattr(ctx, "store", None), "user_setting"):
            override = ctx.store.user_setting("global", "router_mode", "")
            if override in {"off", "auto", "ask", "preset"}:
                self.mode = override
        self.chat_preset = raw.get("chat_preset", "chat")
        self.precise_preset = raw.get("precise_preset", "code")

        self.game_preset = raw.get("game_preset", "game")
        self.cooldown = float(raw.get("cooldown_sec", 900))
        self.threshold = float(raw.get("threshold", 2.0))
        self.sticky_turns = int(raw.get("sticky_turns", 6))

        self.pending: dict[str, tuple[str, str] | str] = {}
        self.states: dict[str, RouteState] = {}

        self._physical_swap_at = 0.0

    def health(self) -> tuple[bool, str]:
        return True, f"режим {self.mode}, сейчас {self._current() or 'неизвестно'}"

    def _state(self, scope: str) -> RouteState:
        return self.states.setdefault(scope or "default", RouteState())

    precise_left = property(lambda self: self._state("default").precise_left,
                            lambda self, value: setattr(self._state("default"),
                                                        "precise_left", value))
    pinned = property(lambda self: self._state("default").pinned,
                      lambda self, value: setattr(self._state("default"), "pinned", value))
    def _set_last_swap(self, value) -> None:

        self._state("default").last_swap = value
        self._physical_swap_at = value

    last_swap = property(lambda self: self._state("default").last_swap,
                         _set_last_swap)
    _pressure_told = property(lambda self: self._state("default").pressure_told,
                              lambda self, value: setattr(self._state("default"),
                                                          "pressure_told", value))

    def classify(self, text: str, input_tokens: int | None = None) -> Decision:
        low = text.lower()
        precise, chat, reasons = 0.0, 0.0, []
        for rx, weight, label in PRECISE_PATTERNS:
            if re.search(rx, low, re.M):
                precise += weight
                reasons.append(label)
        for rx, weight, _label in CHAT_PATTERNS:
            if re.search(rx, low, re.M):
                chat += weight
        if len(text) > 1200:
            precise += 1.0; reasons.append("очень длинная постановка")
        elif len(text) > 400:
            precise += 0.7; reasons.append("длинная постановка")
        elif len(text) > 160:
            precise += 0.3; reasons.append("подробная постановка")
        if len(text) < 40 and precise == 0:
            chat += 1.0
        score = precise - chat
        accurate = score >= self.threshold

        measured = input_tokens if input_tokens is not None else max(1, len(text) // 2)
        long_needed = measured > self.short_context
        if long_needed:
            reasons.append("нужно длинное окно")
        if accurate and long_needed:
            profile = self.long_precise_profile
        elif long_needed:
            profile = self.long_chat_profile
        elif accurate:
            profile = self.precise_profile
        else:
            profile = self.chat_profile
        return Decision(profile, round(score, 2), reasons)

    @hook("turn.start", priority=10)
    def route(self, ev) -> None:
        if not self.enabled or self.mode == "off" or self.app is None:
            return
        text = ev.get("text", "") or ""
        scope = ev.get("scope", "default")
        state = self._state(scope)

        from ely.core.store import is_game_session
        if is_game_session(str(ev.get("session") or "")):
            ev.data["preset"] = self.game_preset
            return

        if waiting := self.pending.get(scope):
            original, target = waiting if isinstance(waiting, tuple) else (waiting, self.precise_profile)
            if AFFIRM.match(text):
                self.pending.pop(scope, None)
                ok, msg, secs = self._swap(target, scope)
                if ok:
                    ev.data["text"] = original
                    state.precise_left = self.sticky_turns
                    return
                ev.cancel("смена модели не удалась")
                ev.data["reply"] = msg
                return
            if DECLINE.match(text):
                self.pending.pop(scope, None)
                ev.data["text"] = original
                return
            self.pending.pop(scope, None)

        if state.pinned:
            return

        manual_thinking = bool(re.search(r"\bподумай\b", text, re.I))
        decision = self.classify(text, ev.get("input_tokens"))
        if manual_thinking:
            target = (self.long_precise_profile
                      if decision.profile in {self.long_chat_profile,
                                              self.long_precise_profile}
                      else self.precise_profile)
            decision = Decision(target, max(self.threshold, decision.score),
                                ["явная просьба подумать", *decision.reasons])

        if self.mode == "preset":
            precise = decision.profile in {self.precise_profile,
                                           self.long_precise_profile}
            ev.data["preset"] = self.precise_preset if precise else self.chat_preset
            if precise:
                state.precise_left = self.sticky_turns
            elif state.precise_left > 0:
                state.precise_left -= 1
                ev.data["preset"] = self.precise_preset
            return

        current = self._current()

        if decision.profile == current:
            if decision.profile in {self.precise_profile, self.long_precise_profile}:
                state.precise_left = self.sticky_turns
            elif state.precise_left > 0:
                state.precise_left -= 1
            return

        if not current and decision.profile != self.precise_profile:
            return

        if current in {self.precise_profile, self.long_precise_profile} and state.precise_left > 0:
            state.precise_left -= 1
            self.log.debug("держу точный профиль ещё %d ходов", state.precise_left)
            return

        since = time.time() - self._physical_swap_at
        if since < self.cooldown:
            self.log.info("смена нужна, но остывание: %d с осталось",
                          int(self.cooldown - since))
            return

        if self.mode == "auto":
            ok, msg, _ = self._swap(decision.profile, scope)
            if ok and decision.profile in {self.precise_profile, self.long_precise_profile}:
                state.precise_left = self.sticky_turns
            elif not ok:
                self.log.warning("автосмена не удалась: %s", msg)
            return

        self.pending[scope] = (text, decision.profile)
        ev.cancel("нужна другая модель")
        ev.data["reply"] = (
            f"Похоже на задачу для точной модели ({decision.explain()}).\n"
            f"Переключиться на «{decision.profile}»? Это займёт "
            f"{self._eta(decision.profile)}, быстрая на это время выгрузится.\n"
            f"«да» — переключаюсь и берусь за твою задачу, "
            f"«нет» — отвечу как есть.")

    @hook("context.pressure")
    def on_pressure(self, ev) -> None:

        if self.app is None or ev.get("compactions", 0) < 2:
            return
        state = self._state(ev.get("scope", "default"))
        models = self.app.registry.services.get("models")
        if models is None:
            return
        current = getattr(models, "current", "")
        profiles = getattr(models, "profiles", {}) or {}

        now = getattr(profiles.get(current), "ctx", 0) or self.app.cfg.model.ctx
        wider = [(n, getattr(p, "ctx", 0)) for n, p in profiles.items()
                 if n != current and getattr(p, "ctx", 0) > now * 1.3]
        if state.pressure_told:
            return
        turn = ev.get("turn")
        if turn is None:
            return
        state.pressure_told = True
        turn.notes.append("контекст переполнен")
        turn._long_hint = True
        self.log.info("контекст сжимался %d раза, окно %d", ev.get("compactions"), now)
        if not getattr(turn, "text", ""):
            return
        if wider:
            best, window = max(wider, key=lambda pair: pair[1])
            turn.text += (
                f"\n\n<i>Контекст сжимался несколько раз за один ход — задача "
                f"крупнее окна в {now} токенов. Есть профиль «{best}» на "
                f"{window}: шире, но медленнее. Переключить — скажи.</i>")
        else:

            turn.text += (
                f"\n\n<i>Контекст сжимался несколько раз за один ход — задача "
                f"крупнее окна в {now} токенов, а профиля с бóльшим окном "
                f"нет. Разбей задачу на части или начни новый разговор: "
                f"дальше я буду терять подробности.</i>")

    @tool("Delegate an implementation task with a clear goal, exact target files and minimal "
          "project context. Exclude private data. Inspect the actual changes and run checks before "
          "accepting the result.", risk=Risk.DANGER)
    def delegate_to_coder(self, goal: str, target_files: list[str], context_files: list[str]) -> dict:
        from .coder import delegate

        return delegate(self.app, goal, target_files, context_files)

    def _swap(self, profile: str, scope: str = "default") -> tuple[bool, str, float]:
        app = self.app
        if app is None:
            return False, "приложение ещё не подставлено", 0.0
        models = app.registry.services.get("models")
        if models is None:
            return False, "плагин моделей не загружен", 0.0
        self.log.info("переключаюсь на профиль %s", profile)
        self._require_context().bus.emit("model.swap.notice", profile=profile, scope=scope,
                          eta=self._eta(profile))
        ok, msg, secs = models.swap_to(profile)
        if ok:
            now = time.time()
            self._physical_swap_at = now
            self._state(scope).last_swap = now
        return ok, msg, secs

    def _current(self) -> str:
        models = self.app.registry.services.get("models") if self.app else None
        return getattr(models, "current", "") if models else ""

    def _eta(self, profile: str) -> str:
        models = self.app.registry.services.get("models") if self.app else None
        secs = models.estimate(profile) if models else 0
        if not secs:
            return "несколько минут (замеров ещё нет)"
        return f"около {int(secs // 60)} мин {int(secs % 60)} с" if secs >= 60 \
            else f"около {int(secs)} с"

    @tool("Select a model profile, use auto to restore automatic routing or pin to keep the "
          "current model.",
          risk=Risk.DANGER)
    def model_route(self, profile: str) -> str:
        scope = current_scope()
        state = self._state(scope)
        if profile == "auto":
            state.pinned = False
            return "маршрутизация снова автоматическая"
        if profile == "pin":
            state.pinned = True
            return f"профиль «{self._current()}» закреплён, автосмены не будет"
        ok, msg, secs = self._swap(profile, scope)
        if ok:
            state.precise_left = self.sticky_turns
        return f"{msg} ({secs:.0f} с)"

    @tool("Explain how a proposed request would be routed without running it.")
    def route_explain(self, text: str) -> str:
        d = self.classify(text)
        state = self._state(current_scope())
        return (f"профиль: {d.profile}, оценка {d.score} при пороге {self.threshold}\n"
                f"признаки: {d.explain()}\n"
                f"сейчас загружен: {self._current() or 'неизвестно'}, "
                f"режим: {self.mode}, липкость: {state.precise_left} ходов; "
                f"длинные профили: {self.long_chat_profile}/{self.long_precise_profile}")

from .discovery import Router as Discovery


class PublicRouter(RouterPlugin, Discovery):
    def setup(self, ctx):
        RouterPlugin.setup(self, ctx)
        self.bus = ctx.bus
