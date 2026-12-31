"""Coordinate Eliza's motivation, initiative and independent study."""

from __future__ import annotations

import json
import logging
import os
import random
import re
import tempfile
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from ely.core import quiet
from ely.core.habits import WEEKDAY_DATIVE
from ely.core.portrait import LOOK
from ely.core.store import GAME_MARK
from ely.core.studio_store import atomic_write
from ely.core.temporal import date_label
from ely.kernel import Context, Manifest, Plugin, Risk, hook, tool

from . import activity, creative
from .art import ART_DRAWS_PER_DAY, ArtTime
from .body import Body
from .diary import (
    DIARY,
    INTENT,
    Diary,
    diary_day,
    log_decision,
    material,
    parse,
    trait_of,
)
from .learning_projects import RULE_SCHEMA, LearningProjects
from .music import MusicTime
from .music import wanted as music_wanted
from .pastimes import GAME_TALKS_PER_DAY, Pastimes, may_talk_game, playing
from .priorities import choose_action, score_action

_log = logging.getLogger("ely.will.plugin")

TICK = 60.0
OPENER_GAP = 2.5 * 3600
OPENERS_PER_DAY = 3
STUDY_GAP = 2 * 3600
STUDY_PER_DAY = 3

STUDY_KINDS = ("gm", "art", "music", "read", "design", "improve")
QUIET = (1, 10)
HUSH = re.compile(r"^\s*(?:элиза\s*,?\s*)?(?:тихо|помолчи|не\s+мешай|"
                  r"не\s+отвлекай|займись\s+своим)\s*[.!]?\s*$", re.I)
WAKE_UP = re.compile(r"^\s*(?:элиза\s*,?\s*)?(?:можешь\s+говорить|"
                     r"болтай|отомри|снова\s+можно)\s*[.!]?\s*$", re.I)

OPENER = (
    '[Служебно: Start a conversation. {where}. The owner has been quiet for {quiet} minutes. '
    'Write one or two friendly sentences. Ask about their day or goal, offer an idea or share '
    'something you learned{notes}. Avoid generic offers of help, progress reports and repeated '
    'openings. This is a greeting. Do not inspect a project or run code. Label unverified '
    'suspicions as guesses.]'
)
STUDY = (
    '[Служебно: The owner is away. Pick a topic of shared or personal interest from recent '
    'conversations ({topics}) or your reading list. Avoid recent subjects and related topics '
    '({recent}). Read two or three current web sources. Save one short memory with the prefix '
    '“Узнала: ” and a source link. Reply in one line with the topic and most interesting '
    'finding.{intents}]'
)
WHERE = {"web": "The owner has the panel open", "tg": "The owner is away from the panel, use Telegram"}

DRAW = (
    '[Служебно: Share a drawing. {where}. The owner has been quiet for {quiet} minutes. Choose '
    'a self-portrait in a particular setting or mood, a recent thought or discovery{notes}, or '
    'a topic from your conversations. For self-portraits, begin the image_prompting description'
    ' with the exact trigger “Автопортрет Элизы”. Follow the sticker reference {look}. Depict '
    'yourself alone unless other people, animals or campaign props are an intentional part of '
    'the scene. Exclude children. Use image_prompting first. If preparation succeeds, call '
    'imagine() without arguments to reuse the prepared prompt, model and negative prompt. '
    'Once the image is ready, write one or two personal sentences explaining the '
    'inspiration. Omit model details and settings.]'
)

DRAW_PER_DAY = 3
DRAW_CHANCE = 0.4

GM_STUDY = (
    '[Служебно: Study one tabletop narration technique for {topic} using public storytelling '
    'resources. Do not use actual player or campaign data. Describe only the scene and leave '
    'decisions to the players. Return one plain line with a link from the search results. Skip '
    'this lesson if nothing is available. Preserve these field labels: ПРИЁМ: <name> | КОГДА: '
    '<scene keywords> | КАК: <technique> | ОТКУДА: <link>]'
)

INTENTS = (
    ' First check your own intentions ({items}). Prefer a learning intention if available and '
    'prefix your answer with its number, e.g. #12 topic — finding.'
)
LAB_WORDS = re.compile(r"опыт|провер|лаборатор|сравн|замер|попроб", re.I)

GAME_TAB = 120
GAME_HOLD = 90 * 60

# Bad counters must not create a new allowance for the current day.
_DAILY_LIMITS = {
    "openers": OPENERS_PER_DAY, "studies": STUDY_PER_DAY, "draws": DRAW_PER_DAY,
    "game_talks": GAME_TALKS_PER_DAY, "art_draws": ART_DRAWS_PER_DAY,
}


def _saved_time(value) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        stamp = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return stamp if 0 <= stamp < 253402300800 else None


def _saved_count(value, fallback: int) -> int:
    if isinstance(value, bool) or isinstance(value, float) and not value.is_integer():
        return fallback
    try:
        count = int(value)
    except (TypeError, ValueError, OverflowError):
        return fallback
    return count if 0 <= count < 2**63 else fallback


def _saved_field(key: str, value: Any, default: Any) -> Any:
    if key in ("boredom", "curiosity", "social"):
        return creative.level(value, default)
    if isinstance(default, int):
        return _saved_count(value, _DAILY_LIMITS.get(key, default))
    if isinstance(default, float):
        stamp = _saved_time(value)
        if stamp is not None:
            return stamp
        # Never interpret an unreadable pause as permission to interrupt.
        return _next_morning(time.time()) if key == "hush_until" else time.time()
    if not isinstance(value, type(default)):
        return default
    if key in ("notes", "log"):
        fields = ("text",) if key == "notes" else ("what", "why")
        return [
            {**row, "at": stamp} for row in value
            if isinstance(row, dict) and (stamp := _saved_time(row.get("at"))) is not None
            and all(isinstance(row.get(field), str) for field in fields)
        ]
    if key == "covers":
        return {title: path for title, path in value.items() if isinstance(path, str)}
    if key == "health_seen":
        seen = {}
        for name, day in value.items():
            try:
                datetime.strptime(day, "%Y-%m-%d")
            except (TypeError, ValueError):
                continue
            seen[name] = day
        return seen
    return value


class WillPlugin(Body, LearningProjects, ArtTime, MusicTime, Pastimes, Plugin):
    manifest = Manifest(name="will", version="0.1.0",
                        provides=["service:will", "hook:turn.start", "hook:creative.finished",
                                  "tool:avatar_act", "tool:avatar_pose", "tool:avatar_expression", "tool:avatar_gesture", "tool:avatar_gaze", "tool:avatar_mood_aura", "tool:avatar_scene_action"])

    def setup(self, ctx: Context) -> None:
        self.ctx = ctx
        self.log = ctx.log
        self.app: Any = None
        raw = getattr(ctx.cfg, "will", None) or {}
        self.enabled = bool(raw.get("enabled", False))
        self.initiative = bool(raw.get("initiative", True))
        self.study = bool(raw.get("study", True))

        self.telegram = bool(raw.get("telegram", False))
        self.draw = bool(raw.get("draw", True))
        self.path = Path(ctx.cfg.paths.home) / "will.json"
        from .lab import Lab
        self.lab = Lab(Path(ctx.cfg.paths.home))
        self._lab_busy = False
        self._learning_busy = False
        self._learning_lock = threading.RLock()
        self._foreground_turns: set[tuple[str, str]] = set()
        self._foreground_epoch = 0
        self.diary = Diary(Path(ctx.cfg.paths.home))
        self._diary_busy = False
        self._diary_retry_at = 0.0
        self._state_lock = threading.RLock()
        self._unreadable = False
        self._broken: bytes | None = None
        self._backed_up = False
        self.mood = self._load()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._next_body = time.time() + 120
        self._seen_owner = 0.0
        self.clock = time.time

    def start(self) -> None:
        if not self.enabled:
            return
        self._thread = threading.Thread(target=self._loop, daemon=True, name="will")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def teardown(self) -> None:
        self.stop()
        self._save()

    def _load(self) -> dict:
        base = {"boredom": 0.0, "curiosity": 30.0, "social": 20.0,
                "opener_at": 0.0, "study_at": 0.0, "day": "", "openers": 0,
                "studies": 0, "hush_until": 0.0, "notes": [],
                "seen_habits": [], "log": [], "draws": 0,

                "game_talks": 0, "game_talk_at": 0.0, "produced": [], "covers": {},
                "design_sent_at": 0.0, "health_day": "", "health_seen": {}, "improve_day": "",

                "gm_topic": 0,

                "study_turn": 0, "art_draws": 0, "creative": {}, "sketch_at": 0.0, "music_sent_at": 0.0}
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            return base
        except OSError as fault:
            # A temporarily inaccessible file may contain perfectly valid decisions.
            self._unreadable = True
            self.log.warning("Cannot read will.json, keeping changes in memory until restart: %s", fault)
            base["hush_until"] = _next_morning(time.time())
            return base
        try:
            got = json.loads(raw)
            if not isinstance(got, dict):
                raise ValueError("expected an object")
        except (ValueError, RecursionError) as fault:
            self._broken = raw
            self.log.warning("Invalid will.json, preserving original on first save: %s", fault)
            base["hush_until"] = _next_morning(time.time())
            return base
        for key in base.keys() & got.keys():
            base[key] = _saved_field(key, got[key], base[key])
        return base

    @hook("creative.finished", priority=50)
    def on_creative(self, ev) -> None:
        creative.receive(self, ev)

    def _save(self) -> None:
        with self._state_lock:
            self._write_state()

    def _write_state(self) -> None:
        if self._unreadable:
            return
        try:
            path = self.path.parent.resolve() / self.path.name
            data = json.dumps(self.mood, ensure_ascii=False, indent=1)
            if self._broken is not None:
                if path.read_bytes() != self._broken:
                    self._unreadable = True
                    self.log.warning("will.json changed during recovery, reload before saving")
                    return
                if not self._backed_up:
                    with tempfile.NamedTemporaryFile(
                        dir=path.parent, prefix="will.broken-", delete=False
                    ) as backup:
                        backup.write(self._broken)
                        backup.flush()
                        os.fsync(backup.fileno())
                    self._backed_up = True
            atomic_write(path, data)
            self._broken = None
        except (OSError, ValueError, RuntimeError) as fault:
            self.log.warning("Could not write will.json: %s", fault)

    @hook("turn.start", priority=4)
    def heard(self, ev) -> None:
        if not activity.personal_turn(self, ev):
            return
        text = str(ev.get("text") or "")
        session = str(ev.get("session") or "")
        if GAME_MARK in session:

            if text and not text.startswith("[Служебно"):
                self.mood["social"] = max(0.0, self.mood["social"] - 25)
                self.mood["boredom"] = 0.0
            return
        if not text.startswith("[Служебно"):
            self.mood["social"] = max(0.0, self.mood["social"] - 40)
            self.mood["boredom"] = 0.0
        desk = desk_ask(text)
        web = self._web() if desk is not None else None
        if desk is not None and web is not None and hasattr(web, "avatar_settings_save"):

            web.avatar_settings_save({"desktop": desk})
            ev.cancel("will:desk")
            ev.data["reply"] = ("Выхожу на рабочий стол." if desk
                                else "Возвращаюсь в панель.")
            return
        asked = body_ask(text)
        if asked is not None:
            self.act(asked[0])
            ev.cancel("will:body")
            ev.data["reply"] = asked[1]
            return
        if HUSH.match(text):
            self.mood["hush_until"] = _next_morning(self.clock())
            log_decision(self.mood, "замолчала до утра", "он попросил тишины")
            self._save()
            ev.cancel("will:hush")
            ev.data["reply"] = "Поняла, не отвлекаю. Если что — я тут."
        elif WAKE_UP.match(text):
            self.mood["hush_until"] = 0.0
            self._save()
            ev.cancel("will:wake")
            ev.data["reply"] = "О, наконец-то. Я как раз хотела кое-что рассказать."

    @tool("Animate the avatar using wave, nod, no, dance, sit, stand, walk, neco or chibi as "
          "appropriate.",
          {"type": "object", "properties": {"act": {"type": "string", "enum": [
              "wave", "nod", "no", "dance", "sit", "stand", "walk", "neco", "chibi"]}},
           "required": ["act"]}, risk=Risk.SAFE)
    def avatar_act(self, act: str) -> str:
        self._require_context().bus.emit("avatar.act", act=act, by="tool")
        return f"сделала: {act}"

    def _loop(self) -> None:
        while not self._stop.wait(TICK):
            try:
                self.tick(time.time())
            except Exception:                            # noqa: BLE001
                self.log.exception("воля: шаг упал")

    def _web(self):
        app = getattr(self, "app", None)
        if app is None:
            return None
        entry = app.registry.plugins.get("local_web")
        return getattr(entry, "instance", None) if entry else None

    def _affect(self):

        app = getattr(self, "app", None)
        if app is None:
            return None
        entry = app.registry.plugins.get("affect")
        return getattr(entry, "instance", None) if entry else None

    def _affect_snapshot(self) -> dict | None:
        """Read the current mood if the service is available."""
        plug = self._affect()
        if plug is None or not getattr(plug, "enabled", True) \
                or not hasattr(plug, "snapshot"):
            return None
        try:
            return plug.snapshot(activity.mood_scope(self))
        except Exception as fault:                          # noqa: BLE001 - Initiative also works without mood tracking
            quiet.warn(_log, "plugin._affect_snapshot: %s", fault)
            return None

    def _nudge_affect(self, delta: dict, note: str) -> None:
        """Apply an event's effect on mood when the service is present."""
        plug = self._affect()
        if plug is None or not hasattr(plug, "nudge"):
            return
        try:
            plug.nudge("default", delta, note)
        except Exception as fault:                 # noqa: BLE001 - A failed adjustment must not stop initiative
            self.log.warning("воля: настроение не сдвинулось: %s", fault)

    def look(self, now: float) -> dict:

        web = self._web()
        owner, game = activity.presence(self)
        seen = float(getattr(web, "avatar_seen", 0.0) or 0.0) if web else 0.0
        desk = bool(web._desktop_alive()) if web and hasattr(web, "_desktop_alive") else False
        state = web.avatar_state() if web else {"state": "sleeping"}
        sound = state.get("sound") if isinstance(state, dict) else None
        sound = sound if isinstance(sound, dict) else {}

        try:
            busy = self._holder()
        except Exception as fault:                       # noqa: BLE001 - Assume playback is inactive if the lock is unreadable
            self.log.debug("воля: замок не прочитан: %s", fault)
            busy = ""
        if not web and not busy and self._tg_reachable():
            ready, _ = self.app.llm.health()
            state = {"state": "idle" if ready else "sleeping", "model": ready}
        return {"owner": owner, "game": game, "visible": desk or now - seen < 20, "playing": playing(busy),
                "panel": now - seen < 20, "state": state.get("state", "idle"),
                "model": bool(state.get("model")),

                "busy_ears": bool(sound.get("video") or sound.get("music"))}

    def tick(self, now: float) -> None:
        mood = self.mood
        today = datetime.fromtimestamp(now).strftime("%Y-%m-%d")
        if mood["day"] != today:
            mood.update(day=today, openers=0, studies=0, draws=0, game_talks=0, art_draws=0)
        see = self.look(now)

        snap = self._affect_snapshot()
        with self._state_lock:
            mood["creative"] = creative.advance(mood.get("creative"), now)

        self._notice_habits()
        idle = see["state"] == "idle"
        quiet_min = (now - see["owner"]) / 60 if see["owner"] else 10 ** 6

        in_game = (now - see["game"] < GAME_HOLD or self._at_table()
                   or now - float(getattr(self._web(), "game_seen", 0.0) or 0.0) < GAME_TAB)

        mood["boredom"] = creative.level(mood["boredom"] + (1.0 if idle else -2.0), 0.0)
        mood["curiosity"] = min(100.0, mood["curiosity"] + .4)
        mood["social"] = min(100.0, mood["social"] + (.8 if see["panel"] else .3))

        if see["visible"] and self._seen_owner and now - self._seen_owner > 1800 and idle:
            self.act("wave")
        if see["visible"]:
            self._seen_owner = now
        if see["visible"] and idle and now > self._next_body:
            self._next_body = now + random.uniform(180, 480)
            self.act(self.pick_body(snap))

        if self.may_check_health(now):
            self.check_health(now)
        if see.get("playing"):
            self._save()
            return
        game_row = self.game_to_talk() if self.initiative else None
        if self.initiative and game_row is not None and may_talk_game(now, see, game_row, mood, hour=datetime.fromtimestamp(now).hour,
                                             tg=self._tg_reachable()):
            self.talk_game(game_row, see)
            self._save()
            return
        risk = self._pulse_risk() if self.initiative else ""
        unresolved = 15 * len(mood.get("health_seen") or {}) + (50 if risk else 0)
        emotion = abs(float((snap or {}).get("valence") or 0.0)) * 20
        candidates: dict[str, float] = {}
        if self.initiative and self.may_open(now, see, quiet_min, in_game, snap):
            annoyance = 20 * int(mood.get("openers") or 0) + (25 if quiet_min < 60 else 0)
            candidates["open"] = score_action(
                "open", interest=mood["social"], unresolved=unresolved,
                emotional=emotion, urgency=min(30.0, quiet_min / 4),
                resource_cost=5, annoyance=annoyance)
        if self.study and self.may_study(now, see, quiet_min, in_game, snap):
            candidates["study"] = score_action(
                "study", interest=min(100, mood["curiosity"] + mood["creative"]["hunger"] / 8),
                unresolved=unresolved + 5 * len(self.intentions()), emotional=emotion,
                urgency=min(35.0, quiet_min / 10), resource_cost=25, annoyance=0)
        if self.may_write_diary(now, see, quiet_min, in_game):
            candidates["diary"] = score_action(
                "diary", interest=25, unresolved=10 * len(self.intentions()),
                emotional=emotion, urgency=15, resource_cost=15, annoyance=0)
        action, _score = choose_action(candidates)
        if action == "open":
            self.open_up(quiet_min, see)
        elif action == "study":
            log_decision(mood, "пошла учиться", f"любопытство {mood['curiosity']:.0f}, "
                                                 f"его нет {quiet_min / 60:.1f} ч; приоритет {_score:.0f}")
            self.go_study()
        elif action == "diary":
            self.write_diary(diary_day(now) or "")
        self._save()

    def pick_body(self, snap: dict | None = None) -> str:

        b = self.mood["boredom"]
        energy = float(snap.get("energy") or 0.0) if snap else 0.0
        if b > 70 and random.random() < .2 and energy > -0.2:
            return "dance"
        if energy < -0.6:
            return "sit"
        choices = ["sit", "walk", "stand"] if b > 30 else ["stand"]
        if energy < -0.3:
            choices = [c for c in choices if c not in ("walk", "stand")] or ["sit"]
        return random.choice(choices)

    def act(self, name: str) -> None:
        ctx = self.ctx
        if ctx is not None and not self._stop.is_set():
            ctx.bus.emit("avatar.act", act=name, by="will")

    def may_open(self, now: float, see: dict, quiet_min: float, in_game: bool,
                 snap: dict | None = None) -> bool:
        m = self.mood
        hour = datetime.fromtimestamp(now).hour

        need = 60.0
        if snap:
            energy = float(snap.get("energy") or 0.0)
            valence = float(snap.get("valence") or 0.0)
            if energy < -0.5 or valence < -0.6:
                return False

            need = max(40.0, min(80.0, 60.0 - 20.0 * valence))
        return ((see["panel"] or self._tg_reachable()) and see["model"] and see["state"] == "idle"
                and not see.get("busy_ears") and not in_game and now > m["hush_until"]
                and not (QUIET[0] <= hour < QUIET[1])
                and 20 <= quiet_min <= 6 * 60 and m["social"] >= need
                and now - m["opener_at"] >= OPENER_GAP and m["openers"] < OPENERS_PER_DAY)

    def _tg(self):
        """Locate a Telegram plugin that can initiate a conversation."""
        app = getattr(self, "app", None)
        entry = app.registry.plugins.get("telegram") if app else None
        plug = getattr(entry, "instance", None) if entry else None
        return plug if plug is not None and hasattr(plug, "initiate") else None

    def _at_table(self) -> bool:

        plug = self._tg()
        chats = [c for c in (getattr(getattr(plug, "tg", None), "admin_chats", None) or [])
                 if str(c).lstrip("-").isdigit()]
        if plug is None or not chats or not hasattr(plug, "_at_table"):
            return False
        try:
            return bool(plug._at_table(int(chats[0])))
        except Exception as error:                   # noqa: BLE001
            self.log.warning("воля: стол игры не проверился: %s", error)
            return False

    def telegram_initiatives_enabled(self) -> bool:
        return bool(
            self.enabled and self.telegram and self.initiative
            and self._thread and self._thread.is_alive() and not self._stop.is_set()
            and self.mood["hush_until"] <= self.clock()
        )

    def _tg_reachable(self) -> bool:

        plug = self._tg() if getattr(self, "telegram", False) else None
        if plug is not None and hasattr(plug, "initiative_available"):
            return plug.initiative_available()
        return plug is not None and bool(getattr(getattr(plug, "tg", None), "admin_chats", None))

    def _can_draw(self) -> bool:
        """Check the drawing tool and daily availability before starting an image."""
        app = getattr(self, "app", None)
        tools = getattr(getattr(app, "registry", None), "tools", {}) or {}
        return (getattr(self, "draw", False) and "imagine" in tools
                and int(self.mood.get("draws") or 0) < DRAW_PER_DAY)

    def open_up(self, quiet_min: float, see: dict | None = None) -> None:

        channel = "web" if see is None or see.get("panel") else "tg"
        web = self._web()
        if channel == "web" and (web is None or not hasattr(web, "initiate")):
            return
        if channel == "tg" and not self._tg_reachable():
            return
        notes = self.mood["notes"][-2:]
        tail = ("; недавно ты узнала: " + " | ".join(n["text"][:160] for n in notes)) if notes else ""

        memory = self.garden_memory() if random.random() < .35 else ""
        if memory:
            tail += f"; или вспомни вслух ваш разговор из сада воспоминаний: {memory}"

        risk = self._pulse_risk()
        if risk:
            tail += f"; обзор предположил риск в его коде: {risk}. Это гипотеза, не подтверждённая поломка; скажи бережно и без утверждения, что уже проверила"

        last = self.diary.last()
        if last and random.random() < .25 and time.time() - float(last.get("at") or 0) < 36 * 3600:
            tail += f"; или поделись мыслью из своего вчерашнего дневника: {str(last['text'])[:200]}"
        drawing = not risk and self._can_draw() and random.random() < DRAW_CHANCE
        if drawing:
            text = DRAW.format(where=WHERE[channel], quiet=int(quiet_min), look=LOOK,
                               notes=("; недавно ты узнала: " + " | ".join(n["text"][:120] for n in notes))
                               if notes else "")
        else:
            if not risk:
                tail += creative.suggestion(self)
            text = OPENER.format(where=WHERE[channel], quiet=int(quiet_min), notes=tail)
        if channel == "web":
            if not web.initiate(text):
                return
        elif not self._tg().initiate(text):
            return
        if drawing:
            self.mood["draws"] = int(self.mood.get("draws") or 0) + 1
        log_decision(self.mood, "нарисовала и прислала" if drawing else "заговорила первой",
                     f"он молчал {int(quiet_min)} мин, тяга поболтать {self.mood['social']:.0f}"
                     + (" — в Telegram" if channel == "tg" else "")
                     + (" — заметила подвох в коде" if risk else "") + (" — вспомнила сад" if memory else ""))
        self.mood.update(opener_at=time.time(), openers=self.mood["openers"] + 1,
                         social=10.0)

        self._nudge_affect({"arousal": 0.1}, "решилась заговорить первой")
        self.log.info("воля: заговорила первой (молчал %d мин)", quiet_min)

    def may_study(self, now: float, see: dict, quiet_min: float, in_game: bool,
                  snap: dict | None = None) -> bool:
        m = self.mood
        if getattr(self, "_learning_busy", False) or getattr(self, "_lab_busy", False):
            return False

        if snap and float(snap.get("energy") or 0.0) < -0.4:
            return False
        return (not see["visible"] and see["model"] and see["state"] == "idle"
                and not in_game and quiet_min >= 60 and m["curiosity"] >= 50
                and now - m["study_at"] >= STUDY_GAP and m["studies"] < STUDY_PER_DAY)

    def habit_topics(self) -> list[str]:

        try:
            rows = self.app.store.habits("default", status="confirmed")
        except Exception as fault:                            # noqa: BLE001 - Infer topics from messages when habits are unavailable
            quiet.warn(_log, "plugin.habit_topics: %s", fault)
            return []
        out: list[str] = []
        for row in rows[:3]:
            topic = str(row.get("topic") or "").strip()
            if not topic:
                continue
            weekday = row.get("weekday")
            day = WEEKDAY_DATIVE[int(weekday)] \
                if isinstance(weekday, int) and 0 <= weekday < 7 else "?"
            out.append(f"«{topic}» (по {day} — он к этому возвращается)")
        return out

    def _notice_habits(self) -> None:

        try:
            rows = self.app.store.habits("default", status="candidate")
        except Exception as fault:                            # noqa: BLE001 - This optional table may be absent
            quiet.warn(_log, "plugin._notice_habits: %s", fault)
            return
        known = self.mood.setdefault("seen_habits", [])
        fresh = [int(r.get("id") or 0) for r in rows
                 if int(r.get("id") or 0) not in known]
        if not fresh:
            return
        known.extend(fresh)
        del known[:-200]
        self.mood["curiosity"] = min(100.0, self.mood["curiosity"] + 12.0)

    def topics(self) -> str:
        habit_part = self.habit_topics()
        rows = activity.recent_topics(self)
        said = [f"[{date_label(r[1])}] {str(r[0])[:120]}" for r in rows if r and r[0]]
        if habit_part:

            return "; ".join(habit_part + said[:5]) or "нет — выбери сама"
        return "; ".join(said[:8]) or "нет — выбери сама"

    def _pulse_risk(self) -> str:
        app = getattr(self, "app", None)
        entry = app.registry.plugins.get("pulse") if app else None
        plug = getattr(entry, "instance", None) if entry else None
        try:
            return plug.fresh_risk() if plug is not None and hasattr(plug, "fresh_risk") else ""
        except Exception as error:                   # noqa: BLE001 - Pulse is optional
            self.log.info("воля: пульс недоступен: %s", error)
            return ""

    def garden_memory(self) -> str:

        try:
            row = activity.memory(self, time.time() - 3 * 86400)
        except Exception as error:                   # noqa: BLE001 - Skip the walk without memory
            self.log.info("воля: сад недоступен: %s", error)
            return ""
        if not row:
            return ""
        when = datetime.fromtimestamp(float(row[2])).strftime("%d.%m")
        return f"«{row[0]}» ({when})" + (f" — запомнилось: {str(row[1])[:160]}" if row[1] else "")

    def recent_studies(self) -> str:
        if not activity.has_sessions(self.app.store.db):
            return "ничего"
        rows = self.app.store.db.execute(
            "SELECT m.content FROM messages m JOIN sessions s ON s.id=m.session_id "
            "WHERE s.scope='will' AND m.session_id LIKE 'will-study-%' "
            "AND m.role='assistant' AND m.content<>'' ORDER BY m.id DESC LIMIT 8").fetchall()
        seen: list[str] = []
        for row in rows:
            head = str(row[0] or "").split("—")[0].split(" - ")[0].strip(" .:«»\n")[:60]
            if head and head.lower() not in (x.lower() for x in seen):
                seen.append(head)
        return "; ".join(seen) or "ничего"

    def next_study_kind(self) -> str:

        turn = int(self.mood.get("study_turn") or 0) + 1
        self.mood["study_turn"] = turn
        if turn % 2 == 0:
            return "lab"
        return STUDY_KINDS[(turn // 2) % len(STUDY_KINDS)]

    def go_study(self) -> None:
        self.mood.update(study_at=time.time(), studies=self.mood["studies"] + 1)
        if self.go_learning():
            self._save()
            return
        kind = creative.agenda(self, self.next_study_kind())
        self._save()

        if kind == "lab":
            wanted = next(((i, t) for i, t in self.available_intentions() if LAB_WORDS.search(t)), None)
            if wanted:
                log_decision(self.mood, "поставила опыт", f"своё намерение: {wanted[1][:80]}")

            if wanted and music_wanted(wanted[1]) and self.music_ready():
                self.go_music(wanted[1])
                return
            if wanted:
                self.lab_start(wanted[1], by="воля", intention_id=wanted[0])
            else:
                self.lab_start("", by="воля")
            return

        if kind == "improve" and self.improve_ready(time.time()):
            log_decision(self.mood, "пошла в мастерскую улучшений", "свободное время, знания накопились")
            self.go_improve()
            return
        if kind == "design" and self.design_ready():
            log_decision(self.mood, "пошла делать макет", "свободное время")
            self.go_design()
            return
        if kind == "music" and self.music_ready():
            wanted = next(((i, t) for i, t in self.available_intentions() if music_wanted(t)), None)
            if not wanted and creative.private_sketch(self):
                return
            self.go_music(wanted[1] if wanted else "")
            return
        if kind == "art" and self.art_ready():
            log_decision(self.mood, "пошла учиться картинкам", "свободное время, Civitai")
            self.go_art()
            return
        if kind == "gm":
            threading.Thread(target=self._gm_study, daemon=True,
                             name="will-gm-study").start()
            return
        threading.Thread(target=self._study, daemon=True, name="will-study").start()

    def _gm_study(self) -> None:
        """Rotate through narrator lessons and save each result as a lesson card."""
        entry = self.app.registry.plugins.get("gm")
        lessons = getattr(getattr(entry, "instance", None), "lessons", None) \
            if entry else None
        if lessons is None:
            self.log.warning("воля: уроки ведущей недоступны — нет плагина gm")
            return
        n = int(self.mood.get("gm_topic") or 0)
        key, topic = lessons.topics[n % len(lessons.topics)]
        self.mood["gm_topic"] = n + 1
        session = f"will-study-gm-{time.time_ns()}"
        try:
            prompt = lessons.language.get("prompt", GM_STUDY).format(topic=topic)
            turn, agent = self._ask(session, prompt, list(WEB_TOOLS))
            evidence = study_sources(getattr(agent, "messages", []) or [])
            said = lessons.add(str(getattr(turn, "text", "") or ""), key, evidence=evidence)
        except Exception as fault:                       # noqa: BLE001
            self.log.warning("воля: урок ведущей сорвался: %s", fault)
            return
        log_decision(self.mood, "училась для ведущей", f"{key}: {said}")
        self.log.info("воля: урок ведущей — %s", said)
        self._save()

    def owner_scopes(self) -> list[str]:

        from ely.core.personal import owner_scopes
        return sorted(owner_scopes(getattr(self, 'app', None)))

    def intentions(self, limit: int = 5) -> list[tuple[int, str]]:

        if getattr(self, "app", None) is None:
            return []
        scopes = ["will", *self.owner_scopes()]
        marks = ",".join("?" * len(scopes))
        try:
            rows = self.app.store.db.execute(
                f"SELECT id, text FROM fact_candidates WHERE status='self_note' AND scope IN ({marks}) "
                "ORDER BY id DESC LIMIT ?", (*scopes, limit)).fetchall()
        except Exception as error:                   # noqa: BLE001 - Skip the agenda without memory
            self.log.info("воля: намерения не прочитались: %s", error)
            return []
        clean = (re.sub(r"^\[заметка себе\]\s*", "", str(r[1])) for r in rows)
        return [(int(r[0]), t.replace(INTENT, "").strip()) for r, t in zip(rows, clean, strict=True)]

    def close_intention(self, note_id: int) -> None:
        self.app.store.db.execute(
            "UPDATE fact_candidates SET status='self_note_done' WHERE id=? AND status='self_note'",
            (int(note_id),))
        self.app.store.db.commit()

    def may_write_diary(self, now: float, see: dict, quiet_min: float, in_game: bool) -> bool:
        """Check timing, journal status and availability before writing an entry."""
        day = diary_day(now)
        if not day:
            return False
        return not self._diary_busy and now >= self._diary_retry_at \
            and see["model"] and see["state"] == "idle" \
            and not in_game and quiet_min >= 30 and not self.diary.written(day)

    def write_diary(self, day: str) -> None:
        if not day or self._diary_busy:
            return
        self._diary_busy = True
        threading.Thread(target=self._diary, args=(day,), daemon=True, name="will-diary").start()

    def _diary(self, day: str) -> None:
        try:
            plug = getattr(self.app.registry.plugins.get("pulse"), "instance", None)
            notes = [n.get("intent", "") for n in ((plug.state.get("notes") if plug else None) or [])
                     if day == datetime.fromtimestamp(float(n.get("at") or 0)).strftime("%Y-%m-%d")]
            text = material(self.app.store, self.mood, day, self.owner_scopes(), lab=self.lab,
                            pulse_notes=notes, snap=self._affect_snapshot(),
                            shared_panel=activity.shared_panel(self))
            turn, _agent = self._ask(f"will-diary-{day}", DIARY.format(material=text))
            answer = str(getattr(turn, "text", "") or "")
            body, wants = parse(answer)
            if answer.startswith("[") and answer.endswith("ответа не было]"):

                self._diary_retry_at = self.clock() + 3600
                self.log.warning("воля: дневник отложен на час — модель не ответила")
                return
            if len(body.split()) < 12:
                self._diary_retry_at = self.clock() + 900
                self.log.warning("воля: дневник не вышел — слишком короткий ответ")
                return
            self._diary_retry_at = 0.0
            snap = self._affect_snapshot() or {}
            self.diary.record(day, body, wants, str(snap.get("emotion") or ""))
            for want in wants:
                self.app.store.add_candidate(f"[заметка себе] {INTENT} {want}", scope="will",
                                             confidence=1.0, status="self_note")
            log_decision(self.mood, "записала день в дневник",
                         f"намерений на завтра: {len(wants)}" if wants else "без планов")
            self._keep_trait(trait_of(answer), day,
                             evidence={"source": "diary", "event": text, "reflection": answer})
            self._save()
            self.log.info("воля: дневник за %s, намерений %d", day, len(wants))
        except Exception as fault:                       # noqa: BLE001 - A journal failure must not stop initiative
            self.log.warning("воля: дневник сорвался: %s", fault)
        finally:
            self._diary_busy = False

    def _keep_trait(self, text: str, day: str, evidence: dict | None = None) -> None:

        # Validate each evening before it counts towards a lasting disposition.
        # Older internal callers supply the extracted statement alone.
        if evidence is not None:
            event = evidence.get("event")
            reflection = evidence.get("reflection")
            if (evidence.get("source") != "diary" or not isinstance(event, str) or not event.strip()
                    or not isinstance(reflection, str) or trait_of(reflection) != text):
                return
        try:
            if not text or not self.repeated_trait(text, day):
                return
            entry = self.app.registry.plugins.get("traits")
            plug = getattr(entry, "instance", None) if entry else None
            if plug is None or not plug.keep(text, f"дневник {day}", evidence=evidence):
                return
            self.trait_kept(text)
            log_decision(self.mood, "поняла о себе", text[:120])
            self.log.info("воля: черта из дневника — %s", text[:120])
        except Exception as fault:                       # noqa: BLE001 - Keep journal entries even if trait processing fails
            self.log.warning("воля: черта из дневника не записалась: %s", fault)

    def panel(self) -> dict:
        """Show motivations, decisions and intentions in the journal panel."""
        m = self.mood
        state = creative.advance(m.get("creative"), self.clock())
        return {"creative": state, "drives": {"скука": round(m["boredom"]), "любопытство": round(m["curiosity"]),
                           "тяга поболтать": round(m["social"])},
                "hush": m["hush_until"] > self.clock(),
                "log": list(reversed(m.get("log") or []))[:25],
                "intentions": [{"id": i, "text": t} for i, t in self.intentions(limit=8)],
                "diary": self.diary.entries(limit=21),
                "busy": self._diary_busy or getattr(self, "_learning_busy", False),
                "projects": self.learning_panel()}

    def lab_list(self) -> dict:
        return {"experiments": self.lab.experiments(), "busy": self._lab_busy}

    def lab_start(self, idea: str = "", by: str = "хозяин", intention_id: int | None = None) -> dict:
        """Run a background practice turn in the sandbox and log its outcome."""
        if self._lab_busy:
            return {"started": False, "result": "опыт уже идёт — дождись итога"}
        if getattr(self, "app", None) is None:
            return {"started": False, "result": "приложение не поднято"}
        self._lab_busy = True
        threading.Thread(target=self._experiment, args=(idea.strip(), by, intention_id), daemon=True,
                         name="will-lab").start()
        return {"started": True, "result": "опыт поставлен — итог появится в лаборатории"}

    def _experiment(self, idea: str, by: str, intention_id: int | None = None) -> None:
        from .lab import EXPERIMENT, stamp
        session = f"will-lab-{stamp()}"
        start = time.time()
        pulse = self._pulse_note()
        why = ("хозяин попросил проверить идею" if idea else "свободное время, хозяина нет")
        prompt = EXPERIMENT.format(why=why, idea=(f"Идея: {idea}. " if idea else ""),
                                   topics=self.topics(), pulse=(f"; из пульса проекта: {pulse}" if pulse else ""),
                                   recent=self.lab.recent_titles())
        try:
            turn, _agent = self._ask(session, prompt)
            text = str(getattr(turn, "text", "") or "")
            item = self.lab.record(at=start, end=time.time(), by=by, idea=idea, text=text,
                                   session=session, intention_id=intention_id,
                                   messages=getattr(_agent, "messages", None))
            self.learn_lab_outcome(item, session, intention_id)

            note = f"Опыт ({item['status']}): {item['title']} — {item['result'][:200]}"
            self.mood["notes"] = (self.mood["notes"] + [{"at": time.time(), "text": note}])[-12:]
            self._save()
            self.log.info("воля: опыт — %s (%d запусков)", item["title"], len(item["runs"]))
        except Exception as fault:                       # noqa: BLE001 - An experience failure must not stop initiative
            self.log.warning("воля: опыт сорвался: %s", fault)
        finally:
            self._lab_busy = False

    def _ask(self, session: str, prompt: str, tools: list[str] | None = None, *, lesson: bool = False):

        agent = self.app.agent(session_id=session, scope="will", role="admin")
        learning = session.startswith('will-learning-')
        if learning:
            with self._learning_lock:
                self.learning_limits(agent)
                self._learning_agent = agent
        if tools:

            self.app.bus.emit("tools.activate", names=list(tools), scope="will", session=session)
        try:
            if lesson:
                if not learning or tools:
                    raise ValueError("Structured reflection is restricted to a tool-free study step")
                if agent.should_stop():
                    raise InterruptedError('учебный шаг уступил живому ходу')
                try:
                    turn = agent.llm.chat_json(
                        [{"role": "user", "content": prompt}], RULE_SCHEMA,
                        max_tokens=agent.llm.cfg.max_tokens,
                        deadline=time.monotonic() + agent.cfg.agent.turn_timeout,
                        on_delta=lambda _: None, abort=agent.abort)
                except Exception as error:
                    if agent.should_stop():
                        raise InterruptedError('учебный шаг уступил живому ходу') from error
                    raise
            else:
                turn = agent.ask(prompt)
            if learning and agent.should_stop():
                raise InterruptedError('учебный шаг уступил живому ходу')
            return turn, agent
        finally:
            if learning:
                self._learning_agent = None
            close = getattr(agent, "close", None)
            if callable(close):
                try:
                    close()
                except Exception as fault:               # noqa: BLE001 - Preserve the result if cleanup fails
                    self.log.warning("воля: сессия %s не закрылась: %s", session, fault)

    def _pulse_note(self) -> str:
        app = getattr(self, "app", None)
        entry = app.registry.plugins.get("pulse") if app else None
        plug = getattr(entry, "instance", None) if entry else None
        note = plug.latest() if plug is not None and hasattr(plug, "latest") else None
        return f"он {note['intent']}" if note else ""

    def _study(self) -> None:
        stamp = datetime.now().strftime("%Y%m%d-%H%M")
        try:
            own = self.intentions()
            intents = INTENTS.format(items="; ".join(f"#{i} {t}" for i, t in own)) if own else ""
            turn, agent = self._ask(f"will-study-{stamp}", STUDY.format(
                topics=self.topics(), recent=self.recent_studies(), intents=intents))
            text = " ".join(str(getattr(turn, "text", "") or "").split())[:400]
            took = re.match(r"^\s*#(\d+)\s*", text)
            if took and int(took.group(1)) in {i for i, _ in own}:
                log_decision(self.mood, "взяла своё намерение", f"#{took.group(1)}")
                text = text[took.end():]
            found = found_anything(getattr(agent, "messages", None) or [])
        except Exception as fault:                       # noqa: BLE001
            self.log.warning("воля: учёба сорвалась: %s", fault)
            return
        if found is False:

            self.log.warning("воля: учёба без находок — сеть не ответила, "
                             "итог не записан: %s", text[:120])
            return
        if text:
            self.mood["notes"] = (self.mood["notes"] + [{"at": time.time(), "text": text}])[-12:]
            self.mood["curiosity"] = 0.0

            if found is True:
                self._nudge_affect({"valence": 0.06}, "нашла материал при чтении")
            self._save()
            self.log.info("воля: поучилась — %s", text[:120])

WEB_TOOLS = ("research", "web_search", "web_fetch")
WEB_FAILED = ("поиск ничего не дал", "ничего не нашлось", "остановлено",
              "не удалось", "ошибка")


def study_sources(messages):
    """Use the source rows returned by the tools, excluding snippets and error text."""
    sources = set()
    for message in messages:
        if not found_anything([message]):
            continue
        lines = str(message["content"]).splitlines()
        for i, line in enumerate(lines):
            url = line.strip()
            if not url.startswith(("https://", "http://")) or len(url.split()) != 1:
                continue
            if message["name"] == "web_search":
                if len(lines) == 1 or (i and re.match(r"^\d+\. ", lines[i - 1])):
                    sources.add(url)
            elif (
                (message["name"] == "web_fetch" and i == 1)
                or (message["name"] == "research" and i and lines[i - 1].startswith("## ["))
            ):
                sources.add(url)
    return sources


def found_anything(messages: list) -> bool | None:
    """Report whether network access yielded anything, or None if unused."""
    web = [str(m.get("content") or "") for m in messages
           if isinstance(m, dict) and m.get("role") == "tool" and m.get("name") in WEB_TOOLS]
    if not web:
        return None
    return any(r.strip() and not r.lstrip().casefold().startswith(WEB_FAILED) for r in web)

def _next_morning(at: float) -> float:
    now = datetime.fromtimestamp(at)
    morning = now.replace(hour=QUIET[1], minute=0, second=0, microsecond=0)
    if morning <= now:
        morning += timedelta(days=1)
    return morning.timestamp()

BODY_ASK = (
    (re.compile(r"^(?:станцуй|потанцуй|танцуй)$", re.I), "dance",
     ("Только никому не показывай.", "Музыку бы… ладно, и так сойдёт.")),
    (re.compile(r"^(?:помаши|поздоровайся|помаши\s+рукой)$", re.I), "wave",
     ("Привет-привет.", "Машу.")),
    (re.compile(r"^(?:сядь|присядь|посиди)$", re.I), "sit", ("Сижу.", "Ладно, передохну.")),
    (re.compile(r"^(?:встань|вставай|поднимайся)$", re.I), "stand", ("Встала.", "Уже.")),
    (re.compile(r"^(?:пройдись|погуляй|походи)$", re.I), "walk", ("Пройдусь.",)),
    (re.compile(r"^(?:кивни)$", re.I), "nod", ("Угу.",)),
    (re.compile(r"^(?:покажи\s+ушки|стань\s+кошкой|неко|мяукни)$", re.I), "neco", ("Мяу. Доволен?",)),
    (re.compile(r"^(?:стань\s+чиби|чиби)$", re.I), "chibi", ("Пуф!",)),
)

def body_ask(text: str) -> tuple[str, str] | None:
    said = re.sub(r"^\s*(?:эй\s*,?\s*)?элиза\s*[,!:—-]?\s*", "", text or "", flags=re.I)
    said = said.strip().rstrip(".!").strip()
    if not said or len(said.split()) > 4:
        return None
    for rx, act, lines in BODY_ASK:
        if rx.match(said):
            return act, random.choice(lines)
    return None

DESK_ON = re.compile(r"^(?:выйди|выходи|иди|перейди|переберись|покажись)\s+на\s+"
                     r"(?:рабочий\s+стол|стол|экран)$", re.I)
DESK_OFF = re.compile(r"^(?:вернись\s+в\s+панель|уйди\s+с\s+(?:рабочего\s+)?(?:стола|экрана)|"
                      r"убери(?:сь)?\s+с\s+(?:рабочего\s+)?(?:стола|экрана))$", re.I)

def desk_ask(text: str) -> bool | None:
    """Recognize requests to move onto the desktop or back to the panel."""
    said = re.sub(r"^\s*(?:эй\s*,?\s*)?элиза\s*[,!:—-]?\s*", "", text or "", flags=re.I)
    said = " ".join(said.strip().rstrip(".!").split())
    if DESK_ON.match(said):
        return True
    if DESK_OFF.match(said):
        return False
    return None

from .journal import Will as Journal


class PublicWill(WillPlugin, Journal):
    def setup(self, ctx):
        WillPlugin.setup(self, ctx)
        Journal.setup(self, ctx)
