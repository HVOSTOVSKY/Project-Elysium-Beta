"""Monitor system health."""

from __future__ import annotations

import logging
import shutil
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ely import hardware
from ely.core import quiet
from ely.kernel import Context, Manifest, Plugin, hook, tool
from ely.providers import managed_server

_log = logging.getLogger("ely.watchdog.plugin")

@dataclass
class Rule:
    key: str
    title: str
    raise_at: float
    clear_at: float
    unit: str = "%"
    hint: str = ""
    inverted: bool = False

@dataclass
class State:
    firing: bool = False
    last_notified: float = 0.0
    value: float = 0.0
    since: float = 0.0
    history: list[float] = field(default_factory=list)

RULES = [
    Rule("disk_root", "Диск /", 90, 85, "%",
         "почисти кэш пакетов: paccache -r, journalctl --vacuum-size=200M"),
    Rule("disk_home", "Диск /home", 90, 85, "%",
         "посмотри, что разрослось: du -xh ~ | sort -h | tail -20"),
    Rule("ram_free", "Свободная память", 1500, 3000, "МБ",
         "закрой лишнее или выгрузи модель: ely models stop", inverted=True),

    Rule("memory_pressure", "Нехватка памяти", 1, 0, "",
         "закрой лишнее или выгрузи модель: ely models stop"),
    Rule("gpu_temp", "Температура GPU", 84, 78, "°C",
         "проверь обдув, не идёт ли тяжёлая задача в фоне"),
]

CHECK_INTERVAL = 120

REVIVE_GAP = 180
LOADING_LIMIT = 15 * 60
REVIVE_PER_HOUR = 3
REMIND_AFTER = 3600
MODEL_SILENCE = 300

def _pidfile_alive(models_list) -> bool:

    import os

    pidfile = getattr(models_list, "pidfile", None)
    try:
        if pidfile is None or not pidfile.exists():
            return False
        pid = int(pidfile.read_text().strip() or 0)
        if pid <= 0:
            return False
        os.kill(pid, 0)
    except (OSError, ValueError):
        return False
    return True

class WatchdogPlugin(Plugin):
    manifest = Manifest(name="watchdog", version="0.1.0",
                        provides=["service:watchdog", "tool:health_report"])

    def setup(self, ctx: Context) -> None:
        self.ctx = ctx
        self.log = ctx.log
        self.app = None
        raw = getattr(ctx.cfg, "watchdog", None) or {}
        self.enabled = raw.get("enabled", True)
        self.interval = float(raw.get("interval_sec", CHECK_INTERVAL))
        self.notify_chat = str(raw.get("notify_chat", "") or "")
        self.state: dict[str, State] = {r.key: State() for r in RULES}
        self.model_down_since = 0.0
        self._last_model_notice = ""
        self._last_warning_silence = 0.0
        self._revives: list[float] = []
        self._revive_wait_said = 0.0
        self._reviving = threading.Event()
        self._last_comfy_notice = 0.0
        self.comfy_silent_since = 0.0
        self.comfy_grace = float(raw.get("comfy_grace_sec", 60))
        self.scratch = Path(ctx.cfg.paths.scratch)
        self.scratch_retention = float(raw.get("scratch_retention_sec", 7 * 86400))
        self._last_cleanup = 0.0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

        self.tests_at = str(raw.get("tests_at", "05:00"))
        self.summary_at = str(raw.get("summary_at", "08:30"))
        workdir = getattr(ctx.cfg.paths, "workdir", Path(ctx.cfg.paths.home) / "workspace")
        self.repo = Path(raw.get("repo") or workdir).expanduser()
        self._morning_busy = threading.Event()

    def start(self) -> None:
        if not self.enabled or self._stop.is_set() or (self._thread and self._thread.is_alive()):
            return
        self._thread = threading.Thread(target=self._loop, daemon=True, name="watchdog")
        self._thread.start()
        self.log.info("наблюдатель запущен, обход раз в %d с", self.interval)

    def stop(self) -> None:
        self._stop.set()

    def teardown(self) -> None:
        self.stop()
        super().teardown()

    def health(self) -> tuple[bool, str]:
        alive = bool(self._thread and self._thread.is_alive())
        firing = [k for k, s in self.state.items() if s.firing]
        return alive, ("тревоги: " + ", ".join(firing)) if firing else "всё спокойно"

    def _loop(self) -> None:
        self._stop.wait(20)
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:
                self.log.exception("обход наблюдателя упал")
            try:
                self._reap_embed()
            except Exception:
                self.log.exception("гашение эмбеддинг-сервера упало")
            try:
                self._morning()
            except Exception:
                self.log.exception("утренняя сводка упала")
            self._stop.wait(self.interval)

    def _morning(self) -> None:
        from . import morning

        ctx = self.ctx
        if ctx is None or self._stop.is_set() or self._morning_busy.is_set():
            return
        now = time.localtime()
        today, hhmm = time.strftime("%Y-%m-%d", now), time.strftime("%H:%M", now)
        path = Path(ctx.cfg.paths.home) / "health" / "morning.json"
        state = morning.load(path)
        if self.tests_at <= hhmm < self.summary_at \
                and state.get("tests_day") != today:
            from ely.core.heavy import holder
            if self._model_busy() or holder(ctx.cfg.paths.home):
                return
            key = "tests_day"
        elif hhmm >= self.summary_at and state.get("summary_day") != today:
            key = "summary_day"
        else:
            return

        def scheduled() -> None:
            if self._stop.is_set() or self.ctx is not ctx:
                return
            state[key] = today
            morning.save(path, state)
            if key == "tests_day":
                self._night_tests(path)
            else:
                self._send_summary(path, today)

        self._in_background(scheduled)

    def _in_background(self, work, *args) -> None:
        def run() -> None:
            try:
                work(*args)
            except Exception:
                self.log.exception("утренняя работа сторожа упала")
            finally:
                self._morning_busy.clear()
        self._morning_busy.set()
        try:
            threading.Thread(target=run, daemon=True, name="watchdog-morning").start()
        except (RuntimeError, OSError):
            self._morning_busy.clear()
            self.log.exception("Could not start scheduled checks")

    def _night_tests(self, path: Path) -> None:
        from . import morning
        ctx = self.ctx
        if ctx is None or self._stop.is_set():
            return
        result = morning.run_tests(Path(ctx.cfg.paths.home))
        state = morning.load(path)
        state["tests"] = result
        morning.save(path, state)
        self.log.info("ночные тесты: %s", result.get("line"))

    def _send_summary(self, path: Path, today: str) -> None:
        from . import morning
        ctx = self.ctx
        if ctx is None or self._stop.is_set():
            return
        state = morning.load(path)
        tests = state.get("tests")
        if not tests or time.strftime("%Y-%m-%d", time.localtime(
                float(tests.get("at", 0)))) != today:
            tests = None
        since = time.time() - 86400
        lines = morning.recent_lines(Path(ctx.cfg.paths.home) / "ely.log",
                                     since)
        app = getattr(self, "app", None)
        entry = app.registry.plugins.get("logwatch") if app else None
        watcher: Any = entry.instance if entry else None
        review = watcher.review("1 day ago", remember=True) if watcher else ""
        text = morning.build(tests, review, morning.hook_failures(lines),
                             morning.model_troubles(lines), self.measure(),
                             morning.changes(self.repo),
                             time.strftime("%d.%m", time.localtime()))
        self._notify(text)

    def _model_busy(self) -> bool:
        import json
        import urllib.request
        ctx = self.ctx
        if ctx is None or not managed_server(ctx.cfg.model):
            return False
        root = ctx.cfg.model.base_url.rsplit("/v1", 1)[0]
        try:
            with urllib.request.urlopen(root + "/slots", timeout=5) as reply:
                return any(s.get("is_processing") for s in json.loads(reply.read()))
        except (OSError, ValueError):
            return False

    def _reap_embed(self) -> None:

        app = getattr(self, "app", None)
        entry = app.registry.plugins.get("memory") if app else None
        memory: Any = entry.instance if entry else None
        reap = getattr(memory, "reap_embed_server", None)
        if callable(reap):
            reap()

    def tick(self) -> None:
        values = self.measure()
        for rule in RULES:
            value = values.get(rule.key)
            if value is None:
                continue
            st = self.state[rule.key]
            st.value = value
            st.history = (st.history + [value])[-30:]

            bad = value < rule.raise_at if rule.inverted else value > rule.raise_at
            good = value > rule.clear_at if rule.inverted else value < rule.clear_at

            if bad and not st.firing:
                st.firing, st.since = True, time.time()
                self._announce(rule, st, first=True)
            elif bad and st.firing and time.time() - st.last_notified > REMIND_AFTER:
                self._announce(rule, st, first=False)
            elif good and st.firing:
                st.firing = False
                self._notify(f"✅ {rule.title} вернулась в норму: "
                             f"{self._fmt(value, rule)}")
        self._check_model()
        self._check_comfy()
        self._cleanup_scratch()

    def _model_stopped_on_purpose(self) -> bool:

        record = (self.app.registry.plugins.get("models")
                  if self.app and self.app.registry else None)
        models_list = getattr(record, "instance", None)
        if models_list is None:
            return False

        return getattr(models_list, "proc", None) is None and not _pidfile_alive(models_list)

    def _models(self):
        record = (self.app.registry.plugins.get("models")
                  if self.app and self.app.registry else None)
        return getattr(record, "instance", None)

    def _revive(self) -> bool:

        ctx = self.ctx
        if ctx is None or self._stop.is_set():
            return False
        models = self._models()
        expected = getattr(models, "expected_profile", lambda: "")()
        if not expected or self._reviving.is_set() \
                or getattr(models, "starting", lambda: False)():
            return False
        if getattr(models, "alive", lambda: True)():
            self._loading_since = 0.0
            return False

        now = time.time()
        if getattr(models, "loading", lambda: False)():
            self._loading_since = getattr(self, "_loading_since", 0.0) or now
            if now - self._loading_since < LOADING_LIMIT:
                return False
        else:
            self._loading_since = 0.0
        from ely.core.heavy import holder
        busy = holder(ctx.cfg.paths.home)
        if busy:
            return False
        self._revives = [t for t in self._revives if now - t < 3600]
        if (self._revives and now - self._revives[-1] < REVIVE_GAP) \
                or len(self._revives) >= REVIVE_PER_HOUR:
            return False
        need = self._model_size_gb(models, expected)
        free = self._mem_available_gb()
        if need and free is not None and free < need * 0.6:
            if now - self._revive_wait_said > REMIND_AFTER:
                self._revive_wait_said = now
                self._notify(f"⚠️ llama-server упал, а поднять «{expected}» "
                             f"сейчас нечем: свободно {free:.1f} ГБ памяти, "
                             f"нужно около {need * 0.6:.0f}. Жду, пока "
                             f"освободится.")
            return False
        self._reviving.set()

        def notice(text: str) -> None:
            try:
                self._notify(text)
            except Exception:
                self.log.exception("Model recovery notification failed")

        def still_needed() -> bool:
            return (not self._stop.is_set() and self.ctx is ctx and self._models() is models
                    and models.expected_profile() == expected and not getattr(models, "starting", lambda: False)()
                    and not holder(ctx.cfg.paths.home))

        def work() -> None:
            try:
                if not still_needed() or models.alive():
                    return
                notice(f"🔁 llama-server упал — поднимаю «{expected}» "
                       "сама, это пара минут.")
                # Both delivery and the health probe may block while the user changes profiles.
                if self._stop.is_set() or models.alive() or not still_needed():
                    return
                self._revives.append(time.time())
                answer = models.model_start(expected)
                if self._stop.is_set() or self.ctx is not ctx:
                    return
                self.log.info("сторож поднял модель: %s", answer)
                if not str(answer).startswith("ОШИБКА"):
                    self.model_down_since = 0.0
                    self._last_model_notice = "up"
                notice(("✅ Модель снова отвечает: " if not str(answer)
                              .startswith("ОШИБКА") else "❌ Поднять не вышло: ")
                             + str(answer)[:300])
            except Exception:
                self.log.exception("сторож не смог поднять модель")
            finally:
                self._reviving.clear()
        try:
            threading.Thread(target=work, daemon=True, name="revive-model").start()
        except (RuntimeError, OSError):
            self._reviving.clear()
            self.log.exception("Could not start model recovery")
            return False
        return True

    @staticmethod
    def _model_size_gb(models, profile: str) -> float:
        prof = (getattr(models, "profiles", {}) or {}).get(profile)
        gguf = getattr(prof, "gguf", "") if prof else ""
        try:
            return Path(gguf).expanduser().stat().st_size / 2**30 if gguf else 0.0
        except OSError:
            return 0.0

    @staticmethod
    def _mem_available_gb() -> float | None:
        try:
            for line in Path("/proc/meminfo").read_text().splitlines():
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) / 2**20
        except OSError:
            return None
        return None

    def _check_model(self) -> None:
        if self.app is None:
            return
        if self._revive():
            return
        ok, _ = self.app.llm.health()
        if ok:
            if self.model_down_since and self._last_model_notice == "warned":
                self._notify("✅ Модель снова отвечает.")
                self._last_model_notice = "up"
            self.model_down_since = 0.0
            return
        if not self.model_down_since:
            self.model_down_since = time.time()
            self._last_model_notice = "down"
            return
        silent = time.time() - self.model_down_since
        if self._model_stopped_on_purpose():
            return
        if silent > MODEL_SILENCE and (self._last_model_notice != "warned"
                                       or silent - self._last_warning_silence >= REMIND_AFTER):
            self._last_model_notice = "warned"
            self._last_warning_silence = silent
            self._notify(f"⚠️ llama-server молчит уже {int(silent // 60)} мин. "
                         f"Поднять: /menu → Модель")

    def _check_comfy(self) -> None:
        comfy = self.app.registry.plugins.get("comfyui").instance \
            if self.app and self.app.registry.plugins.get("comfyui") else None
        if comfy is None or not comfy.process_running():
            self.comfy_silent_since = 0.0
            return
        try:
            responding = comfy.alive()
        except Exception as fault:
            quiet.warn(_log, "plugin._check_comfy: %s", fault)
            responding = False
        if responding:
            self.comfy_silent_since = 0.0
            return
        if not self.comfy_silent_since:
            self.comfy_silent_since = time.time()
        silent = time.time() - self.comfy_silent_since
        if silent >= self.comfy_grace and time.time() - self._last_comfy_notice >= REMIND_AFTER:
            self._last_comfy_notice = time.time()
            self._notify("⚠️ ComfyUI запущен, но порт молчит дольше минуты. "
                         "Промпт не переписываю — перезапусти генератор.")

    def _cleanup_scratch(self) -> None:
        if time.time() - self._last_cleanup < 3600:
            return
        self._last_cleanup = time.time()
        cutoff = time.time() - self.scratch_retention
        removed = 0
        try:
            for path in self.scratch.rglob("*"):
                if path.is_file() and path.stat().st_mtime < cutoff:
                    path.unlink(missing_ok=True)
                    removed += 1
            if removed:
                self.log.info("очистка scratch: удалено %d старых файлов", removed)
        except OSError as error:
            self.log.warning("очистка scratch не удалась: %s", error)

        home_pct = self.state.get("disk_home", State()).value
        if home_pct and home_pct >= 85:

            imagegen = None
            if self.app is not None:
                entry = getattr(getattr(self.app, "registry", None),
                                "plugins", {}).get("imagegen")
                imagegen = entry.instance if entry else None
            if imagegen is not None:
                try:
                    gone = imagegen.cleanup_under_pressure(
                        keep_recent=30, free_needed_mb=500)
                    if gone:

                        self.log.info("imagegen/out: %d файлов в корзину",
                                      len(gone))
                        self._notify(f"Диск дома заполнен на {home_pct:.0f}%: "
                                     f"{len(gone)} старых картинок из "
                                     "imagegen/out убрала в корзину. Место "
                                     "освободится, когда очистишь корзину.")
                except Exception as error:  # noqa: BLE001
                    self.log.debug("imagegen cleanup: %s", error)

    def measure(self) -> dict[str, float]:
        out: dict[str, float] = {}
        for key, path in (("disk_root", "/"), ("disk_home", str(Path.home()))):
            try:
                du = shutil.disk_usage(path)
                out[key] = round((du.total - du.free) / du.total * 100, 1)
            except OSError:
                pass
        info = hardware.memory_status()
        if "free_mb" in info:
            out["ram_free"] = info["free_mb"]
        if "swap_used_mb" in info:
            out["swap_used"] = info["swap_used_mb"]
            if "ram_free" in out:
                out["memory_pressure"] = int(
                    out["swap_used"] > 6000 and out["ram_free"] < 2500
                )
        if (temp := self._gpu_temp()) is not None:
            out["gpu_temp"] = temp
        return out

    @staticmethod
    def _gpu_temp() -> float | None:
        readings = hardware.nvidia_rows("temperature.gpu", all_cards=True)
        return max((t for row in readings if (t := hardware.sensor(row, 150)) is not None), default=None)

    @hook("hook.failed")
    def hook_failed(self, ev) -> None:

        what = str(ev.get("what") or "")
        text = (f"⚠️ {ev.get('owner')}: «{ev.get('event')}» падает "
                f"{ev.get('count')} раз подряд — {ev.get('error')}"
                + (f"\n{what}" if what else "") + "\nПодробности — в ely.log.")
        self.log.warning("тревога: %s", text.replace("\n", " "))

        threading.Thread(target=self._notify, args=(text,), daemon=True,
                         name="ely-hook-alarm").start()

    def _announce(self, rule: Rule, st: State, first: bool) -> None:
        st.last_notified = time.time()
        prefix = "⚠️" if first else "⚠️ всё ещё"
        text = f"{prefix} {rule.title}: {self._fmt(st.value, rule)}"
        if rule.hint:
            text += f"\n{rule.hint}"
        self._notify(text)
        self.log.warning("наблюдатель: %s = %s", rule.key, st.value)

    def _notify(self, text: str) -> None:
        from ely.kernel.notify import deliver

        if self._stop.is_set() or self.ctx is None:
            return
        chat = self.notify_chat
        if chat and not (chat.isascii() and chat.isdigit()):
            self.log.warning("Некорректный адрес для уведомлений")
            return
        if not deliver(self.app, text, chat_id=int(chat) if chat else None, kind="warn"):
            self.log.info("наблюдатель (некому сказать): %s", text.replace("\n", " "))

    @staticmethod
    def _fmt(value: float, rule: Rule) -> str:
        if rule.key == "memory_pressure":
            return "есть" if value else "нет"
        return f"{value:.0f}%" if rule.unit == "%" else f"{value:.0f} {rule.unit}"

    @tool("Summarize system health, warnings and resource pressure.")
    def health_report(self) -> str:
        values = self.measure()
        lines = ["Наблюдение за системой:"]
        for rule in RULES:
            value = values.get(rule.key)
            if value is None:
                continue
            st = self.state[rule.key]
            mark = "⚠️" if st.firing else "ок"
            lines.append(f"  [{mark}] {rule.title}: {self._fmt(value, rule)} "
                         f"(порог {self._fmt(rule.raise_at, rule)})")
        if self.model_down_since:
            lines.append(f"  [⚠️] модель молчит "
                         f"{int((time.time() - self.model_down_since) // 60)} мин")
        hints = [r.hint for r in RULES if self.state[r.key].firing and r.hint]
        if hints:
            lines += ["", "Что делать:"] + [f"  — {h}" for h in hints]
        return "\n".join(lines)
