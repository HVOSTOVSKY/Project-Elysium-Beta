"""Expose Eliza's evolving mood to her conversation context."""

from __future__ import annotations

import logging
import time
from datetime import datetime

from ely.core import quiet
from ely.core.personal import personal_text
from ely.i18n import tr
from ely.kernel import Context, Manifest, Plugin, hook, tool

from . import model as affect
from .appraisal import Appraisal

_log = logging.getLogger("ely.affect.plugin")


def _hour(now: float) -> int:

    return datetime.fromtimestamp(now).hour


class AffectPlugin(Appraisal, Plugin):
    manifest = Manifest(name="affect", version="0.1.0",
                        provides=["service:affect", "hook:creative.appraised", "hook:turn.start",
                                  "hook:turn.end", "hook:prompt.build",
                                  "tool:mood"])

    def setup(self, ctx: Context) -> None:
        self.ctx = ctx
        self.app = None
        self.store = ctx.store
        raw = getattr(ctx.cfg, "affect", None) or {}
        self.enabled = bool(raw.get("enabled", True))


        self._last: dict[str, dict] = {}
        self.setup_appraisal()

    def teardown(self) -> None:
        self._last.clear()

    def health(self) -> tuple[bool, str]:
        return True, "ok" if self.enabled else "выключен ([affect] enabled = false)"


    def _mood(self, scope: str) -> affect.Mood:
        scope = self.canonical_scope(scope)
        row = self.store.mood(scope)
        return affect.Mood(valence=row["valence"], arousal=row["arousal"],
                           energy=row["energy"], updated=row["updated"],
                           note=row["note"])

    def _save(self, scope: str, mood: affect.Mood) -> None:
        self.store.mood_set(scope, valence=mood.valence,
                            arousal=mood.arousal, energy=mood.energy,
                            updated=mood.updated or time.time(),
                            note=mood.note)

    def snapshot(self, scope: str = "default") -> dict:

        scope = self.canonical_scope(scope)
        now = time.time()
        cached = self._last.get(scope)
        if cached and now - cached.get("at", 0) < 5:
            return {k: v for k, v in cached.items() if k != "at"}
        snap = affect.snapshot(self._mood(scope), _hour(now), now)
        self._last[scope] = {**snap, "at": now}
        return snap

    def _shift(self, scope: str, delta: dict, note: str,
               now: float | None = None, *, announce: bool = True) -> dict:

        if not self.enabled:
            return self.snapshot(scope)
        if not delta:
            return self.snapshot(scope)
        now = time.time() if now is None else now
        scope = self.canonical_scope(scope)
        with self.store.db.transaction('сдвиг настроения'):
            mood = affect.apply(affect.decay(self._mood(scope), now), delta, note=note, now=now)
            self._save(scope, mood)
        snap = affect.snapshot(mood, _hour(now), now)
        self._last[scope] = {**snap, "at": now}
        if announce:
            self._require_context().bus.emit("affect.changed", scope=scope, **snap)
        return snap

    def nudge(self, scope: str, delta: dict, note: str) -> dict:

        return self._shift(scope, dict(delta), note)


    @hook("turn.start", priority=2)
    def on_turn_start(self, ev) -> None:

        if not self.enabled or not self.ordinary_turn(ev):
            return
        scope = str(ev.get("scope") or "default")
        text = personal_text(str(ev.get("text") or ""))
        delta, why = affect.from_user_text(text)


        if not delta:
            return
        self.shift_turn(ev, "start", scope, delta, why or "ход без явного тона")

    @hook("turn.end", priority=98)
    def on_turn_end(self, ev) -> None:

        if not self.enabled or not self.ordinary_turn(ev):
            return
        scope = str(ev.get("scope") or "default")
        turn = ev.get("turn")
        delta: dict[str, float] = {}
        why = ""

        steps = int(getattr(turn, "steps", 0) or 0)
        if steps >= 6:
            delta["energy"] = delta.get("energy", 0.0) - 0.05 * (steps // 6)
        if getattr(turn, "stopped", ""):
            delta["valence"] = delta.get("valence", 0.0) - 0.08
            delta["arousal"] = delta.get("arousal", 0.0) + 0.1
            why = why or "ход сорвался"
        if not delta:
            return
        self.shift_turn(ev, "end", scope, delta, why or "законченный ход")

    @hook("prompt.build", priority=51)
    def tell_mood(self, ev) -> None:

        if not self.enabled or ev.get("warm") or not self.ordinary_turn(ev):
            return
        scope = str(ev.get("scope") or "default")
        snap = self.snapshot(scope)
        if abs(snap["valence"]) < 0.15 and abs(snap["arousal"]) < 0.2 \
                and abs(snap["energy"]) < 0.2:
            return
        locale = getattr(self._require_context().cfg, "locale", "ru")
        label = snap["emotion"]
        if label == "soft" and snap["valence"] < -0.5:
            label = "sad"
        feeling = tr(locale, "prompt.feeling_" + label)
        if snap["energy"] <= -0.2:
            fatigue = "exhausted" if snap["energy"] <= -0.5 else "tired"
            feeling += " " + tr(locale, "prompt.feeling_" + fatigue)
        heading = tr(locale, "prompt.mood", feeling=feeling)
        values = ", ".join(f"{snap[key]:.2f}" for key in ("valence", "arousal", "energy"))
        ev.data.setdefault("tail", []).append(f"{heading} {values}")

    @tool("Read Eliza's current mood.")
    def mood(self) -> str:
        scope = self._scope()
        if not self.enabled:
            return "настроение выключено ([affect] enabled = false)"
        snap = self.snapshot(scope)
        return (f"Настроение: валентность {snap['valence']:+.2f}, "
                f"возбуждение {snap['arousal']:+.2f}, силы {snap['energy']:+.2f}.\n"
                f"Чувство: {snap['emotion']}.\n"
                f"{snap['description']}"
                + (f"\nПоследний сдвиг: {snap['note']}."
                   if snap.get("note") else ""))


    @staticmethod
    def _scope() -> str:
        try:
            from ely.core.scope import current_scope
            return current_scope() or "default"
        except Exception as fault:                        # noqa: BLE001 - Use the documented default on failure
            quiet.warn(_log, "plugin._scope: %s", fault)
            return "default"
