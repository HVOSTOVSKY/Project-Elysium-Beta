'Elysium'
from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

from . import creative

ART_DRAWS_PER_DAY = 3

class ArtTime:
    app: Any
    mood: Any
    log: Any
    _save: Any
    _nudge_affect: Any

    def _imagegen(self):
        app = getattr(self, "app", None)
        entry = app.registry.plugins.get("imagegen") if app else None
        plug = getattr(entry, "instance", None) if entry else None
        return plug if plug is not None and hasattr(plug, "art_study") else None

    def art_ready(self) -> bool:
        return self._imagegen() is not None

    def _sees(self) -> bool:
        """Determine whether the active profile supports images."""
        entry = self.app.registry.plugins.get("desktop")
        eyes = getattr(entry, "instance", None) if entry else None
        try:
            return bool(eyes is not None and hasattr(eyes, "_vision") and eyes._vision())
        except Exception as fault:                   # noqa: BLE001 - Preserve the lesson if visual review fails
            self.log.info("воля: зрение не проверилось: %s", fault)
            return False

    def go_art(self) -> None:
        threading.Thread(target=self._art, daemon=True, name="will-art").start()

    def _art(self) -> None:
        from .diary import log_decision
        plug = self._imagegen()
        if plug is None:
            return
        draw = int(self.mood.get("art_draws") or 0) < ART_DRAWS_PER_DAY
        if draw:
            creative.cue(self, "art")
        got = plug.art_study(draw=draw, vision=self._sees())
        if not got.get("ok"):
            log_decision(self.mood, "училась картинкам — без урока", str(got.get("why") or "")[:160])
            self._save()
            return
        card = got["card"]
        note = f"Картинки ({got.get('model')}): {card['technique']} — {card['how']}"
        verdict = got.get("verdict") or {}
        if got.get("drew"):
            self.mood["art_draws"] = int(self.mood.get("art_draws") or 0) + 1
            image = Path(got.get("path") or "")
            stamp = creative.picture_stamp(image)
            if stamp is not None:
                creative.finish(self, "art", (card.get("id"), stamp),
                                card["technique"], True)
            else:
                creative.finish(self, "art", time.time_ns(), card["technique"], False)
                note += " Свою пробу не удалось открыть."
            if stamp is not None and verdict:
                note += f" Своя проба: {verdict.get('score')}/5, {verdict.get('note')}"
        elif got.get("attempted"):
            creative.finish(self, "art", time.time_ns(), card["technique"], False)
            note += " " + (got.get("why") or "Своя проба не вышла.")
        self.mood["notes"] = (self.mood["notes"] + [{"at": time.time(), "text": note[:400]}])[-12:]
        log_decision(self.mood, "училась картинкам", note[:160])
        if not got.get("drew") and not got.get("attempted"):
            self._nudge_affect({"valence": 0.05}, "училась рисовать")
        self._save()
        self.log.info("воля: урок картинкам — %s", note[:160])
