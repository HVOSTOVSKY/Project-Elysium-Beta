'Elysium'
from __future__ import annotations

import re
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from ely.core.autonomy import MIX_TOOLS

from . import creative

GAME_TALK_AFTER = (10 * 60, 3 * 3600)
GAME_TALKS_PER_DAY = 2
CHRONIC_DAYS = 3
PRODUCE_BARS = 16
DESIGN_SEND_GAP = 3 * 86400
QUIET = (1, 9)

GAME_OPENER = (
    '[Служебно: Check in after a game. {line} If appropriate, briefly ask how it went or '
    'celebrate an achievement mentioned in the notes. Use one or two friendly sentences. Avoid '
    'spoilers and unsolicited offers of help.]'
)
PRODUCE = (
    '[Служебно: Your piece {title} [{id}] has reached {bars} bars. Produce a mix with the '
    'music-composer skill. Inspect voices with music_show. Use music_instrument list, then use '
    'and optionally preset for each bass, harmony, melody or percussion voice as appropriate. '
    'Balance volume and pan with music_change. Check music_listen and correct audible issues. '
    'Limit edits to six. Leave notes intact. First line: Сведение: {title} [{id}]. Describe the'
    ' changes and sound in two or three sentences. End with “Показать хозяину: да” only if you '
    'genuinely like it, otherwise “Показать хозяину: нет”.]'
)
PRODUCE_TOOLS = list(MIX_TOOLS)

def playing(holder: str) -> bool:
    """Determine whether a running game holds the VRAM lock."""
    return holder.startswith(("GameSmith:", "Игра:"))

def failing_phases(line: str) -> set[str]:

    m = re.search(r"Не прошли (?:фазы|наборы):\s*(.+)$", line or "")
    return {x.strip() for x in m.group(1).split(",") if x.strip()} if m else set()

def health_news(tests: dict, seen: dict, today: str) -> tuple[list[str], list[str], dict]:
    """Classify new and chronic problems and update their history."""
    now = failing_phases(str(tests.get("line") or ""))
    fresh = {name: seen.get(name, today) for name in now}
    new = sorted(n for n in now if n not in seen)
    day = datetime.strptime(today, "%Y-%m-%d")
    chronic = sorted(n for n, since in fresh.items()
                     if (day - datetime.strptime(since, "%Y-%m-%d")).days >= CHRONIC_DAYS)
    return new, chronic, fresh

def may_talk_game(now: float, see: dict, row: dict | None, mood: dict, *, hour: int, tg: bool = True) -> bool:
    if row is None or see.get("playing") or not see.get("model") or see.get("state") != "idle":
        return False
    since = now - float(row.get("ended") or 0)
    return (GAME_TALK_AFTER[0] <= since <= GAME_TALK_AFTER[1]
            and (see.get("visible") or see.get("panel") or tg)
            and not (QUIET[0] <= hour < QUIET[1]) and now > float(mood.get("hush_until") or 0)
            and int(mood.get("game_talks") or 0) < GAME_TALKS_PER_DAY)

def design_subject(notes: list[dict], diary_line: str, covered: set[str]) -> tuple[str, str] | None:
    """Choose a design subject, prioritizing music that still needs cover art."""
    for n in reversed(notes):
        m = re.match(r"(?:Музыка|Сведение):\s*(.+?)\s*(?:\[[^\]]*\])?\s*—\s*(.*)", str(n.get("text") or ""))
        if m and m.group(1) not in covered:
            title, about = m.group(1).strip(), m.group(2).strip()
            return (f"Обложка: {title}",
                    f"Сделай обложку для моей пьесы «{title}»: крупное название, образ по настроению пьесы "
                    f"({about[:200]}), без лишнего текста, выразительно и чисто.")
    if diary_line.strip():
        return ("Открытка из дневника",
                f"Сделай открытку-настроение по моей записи в дневнике: «{diary_line.strip()[:240]}». "
                "Одна короткая фраза крупно, образ, мягкая палитра.")
    return None

def may_produce(mood: dict, piece_id: str, bars: int) -> bool:
    return bool(piece_id) and bars >= PRODUCE_BARS and piece_id not in (mood.get("produced") or [])

def bars_of(piece) -> int:
    ends = [n.end for t in getattr(piece, "tracks", []) for n in t.notes]
    if not ends:
        return 0
    return int(piece.bar_of(max(ends) - 1e-6))

class Pastimes:
    """Extend WillPlugin with practice activities and model requests."""

    app: Any
    ctx: Any
    mood: Any
    log: Any
    _web: Any
    _tg: Any
    _tg_reachable: Any
    _save: Any
    _ask: Any
    _nudge_affect: Any

    def _plug(self, name: str):
        entry = self.app.registry.plugins.get(name) if getattr(self, "app", None) else None
        return getattr(entry, "instance", None) if entry else None

    def _holder(self) -> str:
        from ely.core.heavy import holder
        return holder(self.ctx.cfg.paths.home) or ""

    def game_to_talk(self) -> dict | None:
        desk = self._plug("desktop")
        return desk.game_to_talk() if desk is not None and hasattr(desk, "game_to_talk") else None

    def talk_game(self, row: dict, see: dict) -> None:
        from .diary import log_decision
        desk = self._plug("desktop")
        line = desk.game_line(row) if desk is not None and hasattr(desk, "game_line") else f"Игра «{row.get('name')}»."
        text = GAME_OPENER.format(line=line)
        web = self._web()
        if (see.get("visible") or see.get("panel")) and web is not None and hasattr(web, "initiate"):
            said = web.initiate(text)
        elif self._tg_reachable():
            said = self._tg().initiate(text)
        else:
            return
        if not said:
            return
        desk.game_talked(row)
        self.mood.update(game_talks=int(self.mood.get("game_talks") or 0) + 1, game_talk_at=time.time())
        log_decision(self.mood, "спросила про игру", str(row.get("name") or "")[:80])
        self._save()

    def design_ready(self) -> bool:
        design = self._plug("design")
        return design is not None and hasattr(design, "compose")

    def go_design(self) -> None:
        threading.Thread(target=self._design, daemon=True, name="will-design").start()

    def _design(self, subject: tuple[str, str] | None = None, piece_id: str = "") -> str:
        from .diary import log_decision
        last = self.diary.last() if hasattr(self, "diary") else None
        covered = set(self.mood.get("covers", {}))
        subject = subject or design_subject(self.mood.get("notes", []), str((last or {}).get("text") or ""), covered)
        if subject is None:
            return ""
        title, prompt = subject
        creative.cue(self, "design")
        attempt = time.time_ns()
        try:
            got = self._plug("design").compose(self.app.llm, title, "post", prompt)
        except Exception as fault:                       # noqa: BLE001 - Design errors must not stop initiative
            creative.finish(self, "design", attempt, title, False)
            self.log.warning("воля: макет не вышел: %s", fault)
            return ""
        picture = Path(got.get("png") or "")
        stamp = creative.picture_stamp(picture)
        if stamp is None:
            creative.finish(self, "design", attempt, title, False)
            return ""
        creative.finish(self, "design", (got.get("id"), stamp), title, True)
        name = title.removeprefix("Обложка: ")
        if title.startswith("Обложка: "):
            self.mood.setdefault("covers", {})[piece_id or name] = got.get("png", "")
            self.mood["covers"][name] = got.get("png", "")
        note = f"Дизайн: {title} — {got.get('summary', '')[:160]}"
        self.mood["notes"] = (self.mood["notes"] + [{"at": time.time(), "text": note}])[-12:]
        log_decision(self.mood, "делала макет", note[:160])
        if not title.startswith("Обложка") and got.get("png") \
                and time.time() - float(self.mood.get("design_sent_at") or 0) >= DESIGN_SEND_GAP and creative.may_share(self):
            tg = self._plug("telegram")
            if tg is not None and hasattr(tg, "notify_owner") and str(
                    tg.notify_owner(f"🎨 {title}. {got.get('summary', '')}"[:900], files=[got["png"]])).startswith("отправлено"):
                self.mood["design_sent_at"] = time.time()
        self._save()
        return got.get("png", "")

    def _produce(self, got: dict) -> dict | None:
        """Refine instrumentation, balance and playback before creating cover art."""
        from .diary import log_decision
        from .lab import stamp
        from .music import parse
        music = self._plug("music")
        try:
            piece = music._load(got["id"] or got["title"])
        except (ValueError, OSError, AttributeError) as fault:
            self.log.info("воля: пьесу не довести: %s", fault)
            return None
        bars = bars_of(piece)
        if not may_produce(self.mood, piece.id, bars):
            return None
        session = f"will-produce-{stamp()}"
        creative.cue(self, "mix")
        try:
            turn, _agent = self._ask(session,
                                     PRODUCE.format(title=piece.title, id=piece.id, bars=bars), tools=PRODUCE_TOOLS)
            updated = music._load(piece.id)
            if (updated.id != piece.id or updated.updated <= piece.updated
                    or (updated.tracks == piece.tracks and updated.mixer == piece.mixer)
                    or not any(t.notes and not t.mute for t in updated.song().tracks)):
                raise ValueError("Нет подтверждённых правок в мастерской")
        except Exception as fault:                       # noqa: BLE001
            creative.finish(self, "mix", session, piece.title, False)
            self.log.warning("воля: сведение сорвалось: %s", fault)
            return None
        text = str(getattr(turn, "text", "") or "").replace("Сведение:", "Музыка:", 1)
        done = parse(text)
        creative.finish(self, "mix", (piece.id, updated.updated), piece.title, True)
        self.mood["produced"] = (list(self.mood.get("produced") or []) + [piece.id])[-50:]
        log_decision(self.mood, "довела пьесу в мастерской", f"«{piece.title}» — {done['result'][:120]}")
        if self.design_ready():
            self._design((f"Обложка: {piece.title}",
                          f"Сделай обложку для моей пьесы «{piece.title}»: крупное название, образ по настроению "
                          f"({done['result'][:200]}), выразительно и чисто."), piece_id=piece.id)
        return dict(done, id=piece.id, title=piece.title)

    def improve_ready(self, now: float) -> bool:

        sd = self._plug("selfdev")
        today = datetime.fromtimestamp(now).strftime("%Y-%m-%d")
        return (sd is not None and hasattr(sd, "improve") and getattr(sd, "enabled", True)
                and self.mood.get("improve_day") != today and sd.store.pending() is None)

    def go_improve(self) -> None:
        self.mood["improve_day"] = datetime.now().strftime("%Y-%m-%d")
        self._save()
        threading.Thread(target=self._improve, daemon=True, name="will-improve").start()

    def _improve(self) -> None:
        from .diary import log_decision
        sd = self._plug("selfdev")
        try:
            hint = self.repeated_failures_hint() if hasattr(self, "repeated_failures_hint") else ""
            idea = sd.pick_idea(self.app.llm, hint=hint) if hint else sd.pick_idea(self.app.llm)
            log_decision(self.mood, "задумала улучшение", f"{idea['title']}: {idea.get('why', '')[:120]}")
            row = sd.improve(idea)
        except Exception as fault:                       # noqa: BLE001 - Workshop errors must not stop initiative
            self.log.warning("воля: мастерская улучшений: %s", fault)
            return
        note = f"Улучшение: {row['title']} — {row['state']}" + (f" ({row.get('reason', '')[:120]})" if row.get("reason") else "")
        self.mood["notes"] = (self.mood["notes"] + [{"at": time.time(), "text": note}])[-12:]
        log_decision(self.mood, "сделала улучшение" if row["state"] == "ждёт" else "улучшение не вышло", note[:160])
        self._nudge_affect({"valence": 0.1 if row["state"] == "ждёт" else -0.05}, "мастерская улучшений")
        self._save()

    def may_check_health(self, now: float) -> bool:
        today = datetime.fromtimestamp(now).strftime("%Y-%m-%d")
        return datetime.fromtimestamp(now).hour >= 7 and self.mood.get("health_day") != today

    def check_health(self, now: float) -> None:
        import json
        from pathlib import Path

        from .diary import log_decision
        today = datetime.fromtimestamp(now).strftime("%Y-%m-%d")
        self.mood["health_day"] = today
        try:
            state = json.loads((Path(self.ctx.cfg.paths.home) / "health" / "morning.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state = {}
        tests = state.get("tests") if isinstance(state.get("tests"), dict) else None
        if not tests or datetime.fromtimestamp(float(tests.get("at") or 0)).strftime("%Y-%m-%d") != today:
            self._save()
            return
        new, chronic, seen = health_news(tests, dict(self.mood.get("health_seen") or {}), today)
        self.mood["health_seen"] = seen
        if new:
            text = ("Утром посмотрела ночные тесты — сломалось новое: " + ", ".join(new)
                    + (f". Давно красные (не новость): {', '.join(chronic)}." if chronic else "."))
            tg = self._plug("telegram")
            if tg is not None and hasattr(tg, "notify_owner"):
                tg.notify_owner("🩺 " + text)
            log_decision(self.mood, "заметила новую поломку", ", ".join(new)[:160])
        else:
            log_decision(self.mood, "посмотрела здоровье",
                         "новых поломок нет" + (f"; давно красные: {len(chronic)}" if chronic else ""))
        self._save()
