'Elysium'
from __future__ import annotations

import re
import time
from typing import Any

from ely.core.autonomy import COMPOSE_TOOLS

from . import creative

MUSIC_WORDS = re.compile(r"музык|мелод|аккорд|гармон|этюд|сочин|композ|ритм|тональн|"
                         r"интервал|созвуч|каденц|контрапункт|пьес", re.I)
MUSIC_TOOLS = list(COMPOSE_TOOLS)
SEND_GAP = 20 * 3600

COMPOSE = (
    '[Служебно: {why}. Use the music-composer skill. Check music_pieces first. Continue your '
    'own unfinished piece by up to eight bars or start a study with music_new and a concept. '
    '{idea}Plan the harmony, enter voices with music_write, then run music_analyze and '
    'music_listen. Correct issues you discover in at most six edits. Recent sessions: {recent}.'
    ' Start with “Музыка: <title> [id]”. Write two to four sentences on the composition and '
    'what analysis and listening revealed. End with “Показать хозяину: да” only if the result '
    'is good enough to share and you want the owner to hear it. Otherwise use “Показать '
    'хозяину: нет”.]'
)

def wanted(text: str) -> bool:
    return bool(MUSIC_WORDS.search(text or ""))

def parse(text: str) -> dict:
    """Extract title, piece, outcome and sharing preference from a session."""
    head = re.search(r"Музыка:\s*(.+?)(?:\s*\[([^\]]+)\])?\s*$", text or "", re.M)
    show = re.search(r"Показать хозяину:\s*(да|нет)", text or "", re.I)
    body = re.sub(r"(?m)^\s*(Музыка:.*|Показать хозяину:.*)$", "", text or "").strip()
    return {"title": head.group(1).strip() if head else "",
            "id": head.group(2).strip() if head and head.group(2) else "",
            "result": re.sub(r"\s+", " ", body)[:600],
            "show": bool(show and show.group(1).lower() == "да")}

def recent(mood: dict) -> str:
    rows = [n["text"] for n in mood.get("notes", []) if str(n.get("text", "")).startswith("Музыка:")]
    return "; ".join(r[:90] for r in rows[-3:]) or "пока не было"

def may_send(mood: dict, now: float | None = None) -> bool:
    return (now or time.time()) - float(mood.get("music_sent_at") or 0) >= SEND_GAP

class MusicTime:
    app: Any
    mood: Any
    log: Any
    _ask: Any
    _nudge_affect: Any
    _save: Any
    """Подмешивается в WillPlugin: self.app, self.mood, self._ask, self.log."""

    def music_ready(self) -> bool:
        app = getattr(self, "app", None)
        return bool(app and app.registry.plugins.get("music"))

    def go_music(self, idea: str = "", by: str = "воля") -> None:
        import threading
        threading.Thread(target=self._compose, args=(idea, by), daemon=True,
                         name="will-music").start()

    def _compose(self, idea: str, by: str) -> None:
        from .diary import log_decision
        from .lab import stamp
        session = f"will-music-{stamp()}"
        why = "хозяин попросил" if by == "хозяин" else "свободное время, хозяина нет"
        prompt = COMPOSE.format(why=why, idea=(f"Своя идея: {idea}. " if idea else ""),
                                recent=recent(self.mood))
        started = time.time()
        creative.cue(self, "music")
        try:
            turn, _agent = self._ask(session, prompt, tools=MUSIC_TOOLS)
            got = parse(str(getattr(turn, "text", "") or ""))
            music = self.app.registry.plugins["music"].instance
            piece = music._load(got["id"])
            if not got["id"] or piece.id != got["id"] or piece.updated < started or not any(
                    t.notes and not t.mute for t in piece.song().tracks):
                raise ValueError("Нет сохранённой пьесы с нотами за эту сессию")
            got["title"] = piece.title
        except Exception as fault:                       # noqa: BLE001 - Music errors must not stop initiative
            creative.finish(self, "music", session, "этюд", False)
            self.log.warning("воля: музыка сорвалась: %s", fault)
            return
        note = f"Музыка: {got['title'] or 'без названия'} — {got['result'][:200]}"
        self.mood["notes"] = (self.mood["notes"] + [{"at": time.time(), "text": note}])[-12:]
        log_decision(self.mood, "сочиняла", note[:160])
        creative.finish(self, "music", (piece.id, piece.updated), piece.title, True)

        produced = self._produce(got) if hasattr(self, "_produce") and got["id"] else None
        if produced:
            got = produced
        if got["show"] and may_send(self.mood) and (by == "хозяин" or creative.may_share(self)):
            if self._send_music(got):
                self.mood["music_sent_at"] = time.time()
        self._save()
        self.log.info("воля: музыка — %s (показать: %s)", got["title"], got["show"])

    def _send_music(self, got: dict) -> bool:

        app = self.app
        music = getattr(app.registry.plugins.get("music"), "instance", None)
        tg = getattr(app.registry.plugins.get("telegram"), "instance", None)
        if music is None or tg is None or not hasattr(tg, "notify_owner"):
            return False
        try:
            piece = music._load(got["id"] or got["title"])
            files = music.render_files(piece)
        except (ValueError, OSError) as error:
            self.log.info("воля: пьесу не показать: %s", error)
            return False
        target = files["mp3"] or files["wav"]
        text = f"🎼 «{piece.title}». {got['result']}"

        covers = self.mood.get("covers") or {}
        cover = covers.get(piece.id) or covers.get(piece.title) or ""
        said = tg.notify_owner(text[:900], files=[str(target)] + ([cover] if cover else []))
        return str(said).startswith("отправлено")
