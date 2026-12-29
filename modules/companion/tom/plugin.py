"""Limit inferences about the other person to the current conversation."""

from __future__ import annotations

import threading
import time
from collections import OrderedDict

from ely.i18n import profile_locale, tr
from ely.kernel import Context, Manifest, Plugin, Risk, hook, tool

from . import model as tom


def _scope_of(ev) -> str:
    return str(ev.get("scope") or "default")


class TomPlugin(Plugin):
    manifest = Manifest(
        name="tom", version="0.1.0",
        provides=["service:tom", "hook:turn.start", "hook:prompt.build",
                  "tool:mind"])

    def setup(self, ctx: Context) -> None:
        self.ctx = ctx
        self.log = ctx.log
        raw = getattr(ctx.cfg, "tom", None) or {}
        self.enabled = bool(raw.get("enabled", True))


        self._beliefs: dict[str, dict[str, tom.Belief]] = {}
        self._last: dict[str, float] = {}
        self._seen: OrderedDict[tuple[str, str, str], None] = OrderedDict()
        self._lock = threading.Lock()

    def teardown(self) -> None:
        self._beliefs.clear()
        self._last.clear()
        self._seen.clear()

    def health(self) -> tuple[bool, str]:
        if not self.enabled:
            return True, "выключен ([tom] enabled = false)"
        alive = sum(len(tom.snapshot(v, now=time.time()))
                    for v in self._beliefs.values())
        return True, f"живых догадок: {alive}"


    def beliefs(self, scope: str) -> dict[str, tom.Belief]:
        return self._beliefs.setdefault(scope, tom.empty())

    def snapshot(self, scope: str = "default") -> list[dict]:

        if not self.enabled:
            return []
        return tom.snapshot(self.beliefs(scope), now=time.time())


    @hook("turn.start", priority=3)
    def on_turn_start(self, ev) -> None:

        if not self.enabled:
            return
        scope = _scope_of(ev)
        text = str(ev.get("text") or "")
        turn = str(ev.get("turn_id") or "")
        key = (scope, str(ev.get("session") or ""), turn)
        with self._lock:
            if turn and key in self._seen:
                return
            now = time.time()
            self._beliefs[scope] = tom.observe(self.beliefs(scope), text, now=now)
            self._last[scope] = now
            if turn:
                self._seen[key] = None
                if len(self._seen) > 2048:
                    self._seen.popitem(last=False)

    @hook("prompt.build", priority=52)
    def tell_beliefs(self, ev) -> None:

        if not self.enabled or ev.get("warm"):
            return
        scope = str(ev.get("scope") or "default")
        seen = self.snapshot(scope)
        if seen:
            locale = profile_locale(self._require_context().cfg)
            heading = tr(locale, "prompt.observations")
            lines = [
                f"- {tr(locale, 'signals.' + tom.SIGNALS[row['kind']])} × {row['hits']}"
                for row in seen
            ]
            ev.data.setdefault("tail", []).append("\n".join([heading, *lines]))

    @tool("Read the current internal state and active considerations.", risk=Risk.SAFE)
    def mind(self) -> str:
        if not self.enabled:
            return "слой выключен ([tom] enabled = false)"
        from ely.core.scope import current_scope
        rows = self.snapshot(current_scope() or "default")
        if not rows:
            return ("Живых догадок нет: либо он ничего о себе не говорил, "
                    "либо старое уже истлело. Смотри на его слова сейчас.")
        lines = ["ДОГАДКИ О НЁМ (живые, не факты):"]
        for row in rows:
            hours = max(0.0, row["ttl_left"]) / 3600.0
            lines.append(f"- {row['wording']} — повторов {row['hits']}, "
                         f"истлеет через {hours:.0f} ч; его слова: "
                         f"«…{row['note']}…»")
        lines.append("Любая его следующая фраза может всё это сменить.")
        return "\n".join(lines)
