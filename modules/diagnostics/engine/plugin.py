"""Adapt llama-server settings to Elysium workloads."""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

from ely.core.llm import LLM
from ely.kernel import Context, Manifest, Plugin, hook, tool

from . import launch, meter
from . import shape as shaping
from .caps import probe
from .gguf import GGUFError, read
from .scripts import foreign_tokens


class EnginePlugin(Plugin):
    manifest = Manifest(name="engine", version="0.1.0",
                        provides=["service:engine", "tool:engine_status",
                                  "tool:engine_reset"])

    def setup(self, ctx: Context) -> None:
        self.ctx, self.log, self.store = ctx, ctx.log, ctx.store
        self.client = getattr(ctx, "llm", None) or LLM
        raw = dict(getattr(ctx.cfg, "engine", None) or {})
        self.enabled = bool(raw.get("enabled", True))
        self.speculative = str(raw.get("speculative", "auto") or "auto")
        self.draft_max = int(raw.get("draft_max", 0) or 0)
        self.cache_ram_mb = int(raw.get("cache_ram_mb", -1))
        self.script_guard = bool(raw.get("script_guard", True))
        self.store.db.executescript(meter.SCHEMA)
        self.home = Path(ctx.home) / "engine"
        self.home.mkdir(parents=True, exist_ok=True)
        self.plan_file = self.home / "launch.json"
        self._banned: dict[str, list[int]] = {}
        self._preparing: set[str] = set()
        self._fixed_once: set[str] = set()
        self.last_plan = self._load_plan()
        if not self.enabled:
            return
        owner = self.manifest.name
        self.client.add_shaper(self.shape_request, owner=owner)
        self.client.add_observer(self.observe, owner=owner)

        gguf = str(getattr(self.client._profile, "gguf", "") or "") \
            or self._saved_gguf()
        if gguf:
            self._prepare_async(gguf)

    def teardown(self) -> None:
        self.client.remove_extension(self.shape_request)
        self.client.remove_extension(self.observe)

        self.client.remove_extensions_of(self.manifest.name)

    def health(self) -> tuple[bool, str]:
        if not self.enabled:
            return True, "выключен ([engine] enabled = false)"
        spec = self.last_plan.get("spec") or "без спекуляции"
        return True, f"запуск: {spec}"

    @hook("model.command", priority=50)
    def on_command(self, ev) -> None:
        """Add options justified by the selected model weights."""
        if not self.enabled:
            return
        prof, cmd = ev.get("prof"), ev.get("cmd")
        gguf = str(getattr(prof, "gguf", "") or "")
        if not gguf or not isinstance(cmd, list):
            return
        try:
            caps = probe(gguf)
        except (OSError, GGUFError) as error:
            self.log.warning("движок: не прочитал заголовок %s: %s — "
                             "запускаю без добавок", gguf, error)
            return
        key = meter.model_key(gguf)
        want = str(getattr(prof, "speculative", "") or self.speculative)
        plan = launch.plan(
            caps, cmd, speculative=want,
            verdict=meter.verdict_of(self.store.db, key, "spec"),
            draft_max=self.draft_max, total_mb=launch.available_ram_mb(),
            cache_mb=self.cache_ram_mb)
        if int(ev.get("attempt") or 1) >= 2:

            note = launch.lighten(cmd, plan)
            if not note:
                return
            plan.notes.append(note)
        plan.apply(cmd)
        self.last_plan = {"profile": str(ev.get("profile") or ""),
                          "model": key, "spec": plan.spec,
                          "args": plan.args, "replace": plan.replace,
                          "notes": plan.notes,
                          "caps": caps.line(), "at": time.time()}
        self._save_plan()
        self.log.info("движок для «%s» (%s): %s", ev.get("profile"),
                      caps.line(), "; ".join(plan.notes))

    @hook("model.up", priority=50)
    def on_up(self, ev) -> None:
        """Check the running server settings and prepare token restrictions."""
        cmd = ev.get("cmd")
        if isinstance(cmd, list) and self.last_plan.get("spec") \
                and "--spec-type" not in cmd:

            self.last_plan["spec"] = ""
            self.last_plan.setdefault("notes", []).append(
                "сервер не поднялся с добавками — запущен без них")
            self._save_plan()
        gguf = str(getattr(self.client._profile, "gguf", "") or "")
        if self.enabled and gguf:
            self._prepare_async(gguf)

    def _saved_gguf(self) -> str:
        """Find the weights recorded by the supervisor for the active profile."""
        if getattr(self._require_context().cfg.model, "protocol", "native") != "native":
            return ""
        try:
            name = (Path(self._require_context().home) / "current-model").read_text(
                encoding="utf-8").strip()
        except OSError:
            return ""
        prof = (getattr(self._require_context().cfg, "profiles", None) or {}).get(name)
        return str(getattr(prof, "gguf", "") or "")

    def _load_plan(self) -> dict:
        try:
            data = json.loads(self.plan_file.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_plan(self) -> None:
        try:
            self.plan_file.write_text(json.dumps(self.last_plan,
                                                 ensure_ascii=False, indent=1),
                                      encoding="utf-8")
        except OSError as error:
            self.log.warning("движок: план запуска не записался: %s", error)

    def shape_request(self, body: dict, profile) -> dict:
        ctx = int(getattr(profile, "ctx", 0) or getattr(self._require_context().cfg.model,
                                                         "ctx", 0) or 0)
        for fixed in shaping.fix_quirks(body, ctx):
            name = fixed.split(":", 1)[0]
            if name not in self._fixed_once:
                self._fixed_once.add(name)
                self.log.warning("движок поправил запрос под сервер: %s "
                                 "(поправь пресет, чтобы не зависеть от "
                                 "этой подстраховки)", fixed)
        gguf = str(getattr(profile, "gguf", "") or "")
        if self.script_guard and gguf:
            banned = self._banned_for(gguf)
            if banned:
                shaping.guard_scripts(body, banned)
        return body

    def _banned_for(self, gguf: str) -> list[int] | None:
        key = meter.model_key(gguf)
        if key in self._banned:
            return self._banned[key]

        self._prepare_async(gguf)
        return None

    def _prepare_async(self, gguf: str) -> None:
        key = meter.model_key(gguf)
        if key in self._banned or key in self._preparing:
            return
        self._preparing.add(key)
        threading.Thread(target=self._prepare, args=(gguf, key),
                         name="ely-engine-vocab", daemon=True).start()

    def _prepare(self, gguf: str, key: str) -> None:
        cache = self.home / ("scripts-" + re.sub(r"[^\w.-]", "_", key) + ".json")
        try:
            try:
                ids = json.loads(cache.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                g = read(gguf, tokens=True)
                tokens = g.meta.get("tokenizer.ggml.tokens")
                if not isinstance(tokens, list):
                    ids = []
                else:
                    types = g.meta.get("tokenizer.ggml.token_type")
                    ids = foreign_tokens(
                        tokens, types if isinstance(types, list) else None,
                        str(g.meta.get("tokenizer.ggml.model") or ""))
                cache.write_text(json.dumps(ids), encoding="utf-8")
            self._banned[key] = [int(i) for i in ids]
            self.log.info("движок: запрет чужих письменностей для %s — %d "
                          "токенов", key.split(":")[0], len(ids))
        except (OSError, GGUFError, ValueError) as error:
            self._banned[key] = []
            self.log.warning("движок: словарь %s не разобран: %s", gguf, error)
        finally:
            self._preparing.discard(key)

    def observe(self, body: dict, reply, seconds: float, preset: str) -> None:
        timings = getattr(reply, "timings", None) or {}
        profile = self.client._profile
        gguf = str(getattr(profile, "gguf", "") or "")
        if not timings or not gguf:
            return
        key = meter.model_key(gguf)
        spec = str(self.last_plan.get("spec") or "on") \
            if self.last_plan.get("model") == key else "on"
        meter.record(self.store.db, key, timings, preset=preset, spec=spec,
                     wall=seconds)
        if "draft_n" in timings:
            self._judge(key)

    def _judge(self, key: str) -> None:
        verdict, reason = meter.judge_spec(self.store.db, key)
        if not verdict or verdict == meter.verdict_of(self.store.db, key,
                                                      "spec"):
            return
        meter.set_verdict(self.store.db, key, "spec", verdict, reason)
        if verdict == "off":
            self.log.warning("движок: спекуляция на %s не окупается — %s. "
                             "Со следующего запуска модели её не будет.",
                             key.split(":")[0], reason)
        else:
            self.log.info("движок: спекуляция на %s окупается — %s",
                          key.split(":")[0], reason)

    @tool("Show inference engine state and model settings.")
    def engine_status(self) -> str:
        return self.report()

    @tool("Reset inference engine state. Only request all_models when the entire set is in scope.",
          side_effects=True)
    def engine_reset(self, all_models: bool = False) -> str:
        profile = self.client._profile
        gguf = str(getattr(profile, "gguf", "") or "")
        if not all_models and not gguf:
            return "модель не загружена — сбрасывать нечего (или all_models=true)"
        n = meter.reset(self.store.db, "" if all_models else meter.model_key(gguf))
        return (f"сброшено вердиктов: {n}. Вступит в силу при следующем "
                f"запуске модели.")

    def brief(self) -> dict:
        """Summarize active settings and performance for the panel."""
        profile = self.client._profile
        gguf = str(getattr(profile, "gguf", "") or "")
        if not self.enabled or not gguf:
            return {}
        key = meter.model_key(gguf)
        s = meter.summary(self.store.db, key)
        plan = self.last_plan if self.last_plan.get("model") == key else {}
        return {"spec": str(plan.get("spec") or ""),
                "accept": s.accept, "gen_tps": s.gen_tps,
                "guard": len(self._banned.get(key) or [])}

    def describe(self, prof) -> str:

        gguf = str(getattr(prof, "gguf", "") or "")
        try:
            caps = probe(gguf)
        except (OSError, GGUFError):
            return "файл весов не читается"
        label = caps.label.replace("x", "×") if caps.label else ""
        bits = [("MoE " if caps.experts else "плотная ") + label,
                caps.quant, f"{caps.size / 2**30:.1f} ГБ"]
        ctx = int(getattr(prof, "ctx", 0) or 0)
        if ctx:
            bits.append(f"окно {ctx // 1000}k")
        if caps.mtp:
            bits.append("MTP")
        s = meter.summary(self.store.db, meter.model_key(gguf))
        if s.gen_tps:
            bits.append(f"≈{s.gen_tps:.2f} ток/с".replace(".", ","))
        return " · ".join(b.strip() for b in bits if b and b.strip())

    def report(self) -> str:
        lines = ["Движок — надстройка над llama-server."]
        profile = self.client._profile
        gguf = str(getattr(profile, "gguf", "") or "")
        if not gguf:
            lines.append("Модель не загружена (или внешняя, без профиля).")
        else:
            key = meter.model_key(gguf)
            try:
                lines.append(f"Загружено: {Path(gguf).name} — "
                             f"{probe(gguf).line()}")
            except (OSError, GGUFError):
                lines.append(f"Загружено: {Path(gguf).name}")
            if self.last_plan.get("model") == key:
                lines.append("Запуск: " + "; ".join(self.last_plan.get("notes")
                                                    or ["без добавок"]))
            s = meter.summary(self.store.db, key)
            if s.runs:
                bits = [f"обращений за неделю: {s.runs}"]
                if s.gen_tps is not None:
                    bits.append(f"генерация {s.gen_tps:.2f} ток/с")
                if s.prompt_tps is not None:
                    bits.append(f"разбор промпта {s.prompt_tps:.0f} ток/с")
                if s.cache_share is not None:
                    bits.append(f"из кэша {s.cache_share:.0%} промпта")
                if s.accept is not None:
                    bits.append(f"угадано {s.accept:.0%} токенов")
                if s.spec_tps and s.plain_tps:
                    where = ("на длинном контексте" if s.long_ctx
                             else "на коротком")
                    bits.append(f"{where} со спекуляцией {s.spec_tps:.2f} "
                                f"против {s.plain_tps:.2f} ток/с без неё")
                lines.append("Замеры: " + ", ".join(bits) + ".")
            banned = self._banned.get(key)
            if self.script_guard:
                lines.append(
                    f"Запрет иероглифов/каны/хангыля: {len(banned)} токенов."
                    if banned else "Запрет иероглифов: словарь ещё готовится.")
        rows = self.store.db.execute(
            "SELECT model, feature, verdict, reason, at FROM engine_verdicts "
            "ORDER BY at DESC LIMIT 10").fetchall()
        if rows:
            lines.append("Вердикты по замерам:")
            for model, feature, verdict, reason, at in rows:
                when = time.strftime("%d.%m %H:%M", time.localtime(at))
                word = "окупается" if verdict == "on" else "выключено"
                lines.append(f"  {model.split(':')[0]} — {feature}: {word} "
                             f"({reason}; {when})")
        lines.append(self._profiles_line())
        return "\n".join(lines)

    def _profiles_line(self) -> str:
        """Preview planned settings for each available model profile."""
        parts = []
        for name, prof in (getattr(self._require_context().cfg, "profiles", None) or {}).items():
            gguf = str(getattr(prof, "gguf", "") or "")
            try:
                caps = probe(gguf)
            except (OSError, GGUFError):
                parts.append(f"{name}: файл весов не читается")
                continue
            verdict = meter.verdict_of(self.store.db, meter.model_key(gguf), "spec")
            want = str(getattr(prof, "speculative", "") or self.speculative)
            _args, kind, note = launch.speculation(caps, want, verdict,
                                                   self.draft_max)
            parts.append(f"{name}: {kind or 'без спекуляции'} — {note}")
        return "Профили:\n  " + "\n  ".join(parts) if parts else ""
