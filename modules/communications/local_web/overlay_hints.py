"""Isolated, tool-free hints for a running GameSmith overlay."""

import secrets
import threading

from ely.core import game_hints, heavy
from ely.core.llm import LLMError
from ely.i18n import profile_locale, tr


class OverlayHints:
    def __init__(self, panel):
        self.panel = panel
        self.key = secrets.token_urlsafe(32)
        self.release_key = secrets.token_urlsafe(32)
        self.path = panel.ctx.cfg.paths.home / "games" / "overlay-hints.json"
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.thread = None

    def enabled(self):
        return (
            self.panel.role == "admin" and self.panel.enabled and not self.stop.is_set()
        )

    def pending(self):
        return game_hints.pending(self.path)

    def start(self):
        if self.enabled() and self.path.is_file() and not self.thread:
            self.thread = threading.Thread(
                target=self._worker, daemon=True, name="game-hints"
            )
            self.thread.start()

    def _worker(self):
        while not self.stop.wait(15):
            try:
                self.flush()
            except Exception as error:
                self.panel.log.warning("GameSmith hint · %s", type(error).__name__)

    def _answer(self, row):
        cfg = self.panel.ctx.cfg
        model = self.panel.app.llm
        if heavy.holder(cfg.paths.home):
            return ""
        try:
            if not model.health()[0]:
                return ""
        except (LLMError, OSError):
            return ""
        return game_hints.answer(model, row, cfg)

    def request(self, data):
        row = game_hints.question(data)
        if not self.enabled() or not self.lock.acquire(blocking=False):
            raise ValueError("Game hints busy or unavailable")
        try:
            answer = self._answer(row)
            if not self.enabled():
                raise ValueError("Game hints disabled")
            if answer:
                game_hints.acknowledge(self.path, [row])
                return {"queued": False, "text": answer}
            game_hints.enqueue(self.path, row)
            self.start()
            return {
                "queued": True,
                "text": tr(profile_locale(self.panel.ctx.cfg), "game_hints.overlay"),
            }
        finally:
            self.lock.release()

    def flush(self):
        if not self.enabled():
            return
        with self.lock:
            pending = self.pending()
            if not pending or not self.enabled():
                return
            row = pending[0]
            answer = self._answer(row)
            if answer and self.enabled():
                text = f"{row['game']} · {answer}"
                self.panel.feed.add("notice", text=text, level="info", about=text[:200])
                game_hints.acknowledge(self.path, [row])
