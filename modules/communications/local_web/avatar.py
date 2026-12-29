"""Manage Eliza's panel avatar, voice settings, listening and speech."""

from __future__ import annotations

import base64
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from ely.kernel import hook

from .avatar_layers import Layers
from .room import RoomEars

SCOPE = "web:local"

REPLY_FEEL_SECONDS = 90.0
DESKTOP = Path(__file__).with_name("desktop.py")

SETTINGS: dict[str, tuple[Any, Any]] = {
    "avatar": (True, bool),
    "voice_mode": ("button", ("off", "button", "always")),
    "speak": ("voice", ("never", "voice", "always")),
    "voice": ("", str),
    "desktop": (False, bool),

    "desktop_mode": ("body", ("body", "window")),

    "avatar_kind": ("3d", ("3d", "2d")),
    "size": ("m", ("s", "m", "l")),
    "sensitivity": (3, int),

    "wake": (True, bool),

    "quality": ("high", ("high", "low")),
}
WAV_MAX = 1_600_000
FIRST_CHUNK, CHUNK = 110, 230
VOICE_JOBS_KEEP = 6
MODEL_CHECK_SEC = 15.0

_FEEL = (
    ("argue", r"^\s*нет[,.!]|не согласн|вот почему|на самом деле|ошибаешься|"
              r"не так[,.]|спорно|я против"),
    ("soft", r"прости|жаль|обнима|держись|сочувств|мне грустно|бережн|"
             r"понимаю,? как"),
    ("annoyed", r"опять\b|бесит|ну вот\b|серьёзно\?|сколько можно|"
                r"не ответила|упал[аио]?\b|ошибка"),
    ("surprised", r"\bого\b|\bвау\b|ничего себе|не может быть|неожиданно"),
    ("smirk", r"ну-ну|😏|ладно уж|конечно же|как скажешь|ага, конечно"),
    ("love", r"❤️|🥰|люблю тебя|обожаю|целую|ты мне дорог"),
    ("proud", r"горжусь|сама справилась|мы справились|получилось лучше|"
               r"идеально сделано"),
    ("confused", r"не понимаю|запутал|что происходит|как это вообще|"
                 r"странно выглядит|погодите"),
    ("curious", r"расскажи подробнее|мне любопытно|а что если|интересно,"
                r"почему|хочу разобраться"),
    ("sleepy", r"хочу спать|сонная|засыпаю|доброй ночи|спокойной ночи"),
    ("happy", r"\bха(ха)+|😄|😊|🙂|😁|отлично|класс|ура\b|рада\b|"
              r"здорово|получилось|готово"),
    ("think", r"\bхм\b|интересно|давай подумаем|может быть|не уверена|"
              r"зависит от"),
)

_ACT_EMOTIONS = {
    "wave": "happy", "greet": "happy", "nod": "proud",
    "dance": "happy", "heart": "love", "hug": "soft",
    "sleep": "sleepy", "think": "think", "confused": "confused",
    "surprised": "surprised", "facepalm": "annoyed", "shrug": "confused",
    "celebrate": "proud", "cheer": "happy", "peek": "curious",
}

def emotion_of(text: str) -> str:
    low = (text or "").lower()
    for feel, rx in _FEEL:
        if re.search(rx, low):
            return feel
    if low.rstrip().endswith("?"):
        return "think"
    return "neutral"

def mood_intensity(mood: dict | None) -> float:

    if not mood:
        return 0.0
    v = abs(float(mood.get("valence") or 0.0))
    a = abs(float(mood.get("arousal") or 0.0))
    tired = max(0.0, -float(mood.get("energy") or 0.0))
    return round(min(1.0, max(v, a, tired * 0.8) / 0.7), 2)

def reply_feel(job: dict) -> str:

    feel = emotion_of(str(job.get("text") or ""))
    if feel == "neutral" and int(job.get("tool_calls") or 0) >= 2 \
            and not str(job.get("stopped") or ""):
        return "proud"
    return feel

_FACE_EMOTIONS = frozenset(feel for feel, _rx in _FEEL) | {
    "happy", "soft", "love", "proud", "surprised", "curious", "confused",
    "think", "annoyed", "argue", "smirk", "sleepy", "neutral"}

def chunks_for_voice(text: str, first: int = FIRST_CHUNK,
                     rest: int = CHUNK) -> list[str]:
    """Keep the first spoken fragment short to reduce startup latency."""
    from plugins.tts.plugin import speakable, speech_chunks

    return speech_chunks(speakable(text), first, rest)


AVATAR_PAGE = """<!doctype html>
<html lang="ru" class="ely-desktop"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Элиза</title>
<style>
@font-face{font-family:"Unbounded";font-weight:500;font-display:swap;
  src:url(/static/fonts/unbounded-cyrillic-500-normal.woff2) format("woff2");
  unicode-range:U+0301,U+0400-045F,U+0490-0491,U+04B0-04B1,U+2116}
@font-face{font-family:"Unbounded";font-weight:500;font-display:swap;
  src:url(/static/fonts/unbounded-latin-500-normal.woff2) format("woff2");
  unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+2000-206F}
</style>
<link rel="stylesheet" href="/static/avatar.css?v=__GAMEV__">
__IMPORTMAP__
</head><body><div class="ely-desk-grip" title="Тащи, чтобы двигать"></div>
<script src="/static/avatar.js?v=__GAMEV__"></script>
</body></html>
"""

IMPORTMAP = """<script type="importmap">{"imports":{
"three":"/static/vendor/three/three.module.min.js",
"three/addons/":"/static/vendor/three/addons/",
"@pixiv/three-vrm":"/static/vendor/three-vrm.module.min.js"}}</script>"""
AVATAR_PAGE = AVATAR_PAGE.replace("__IMPORTMAP__", IMPORTMAP)

class AvatarMixin(Layers):
    """Panel controls for the avatar, voice and desktop window."""

    app: Any
    ctx: Any
    log: Any
    port: int
    _jobs: dict
    _jobs_lock: Any
    chat_send: Any

    def _avatar_init(self) -> None:
        self._voice_jobs: dict[str, dict] = {}
        self._voice_lock = threading.Lock()
        self._desktop: subprocess.Popen | None = None
        self._desktop_lock = threading.Lock()
        self._model_seen = (0.0, True)
        self._feelings: dict[str, str] = {}

        self._affect: dict[str, dict] = {}
        self._acts: list[dict] = []
        self._acts_lock = threading.Lock()
        self._act_seq = 0
        self._layers_init()
        self.avatar_seen = 0.0
        self._room = RoomEars(self.log)

    @hook("affect.changed")
    def on_affect(self, ev) -> None:

        scope = str(ev.get("scope") or "")
        if scope:
            self._affect[scope] = {k: ev.get(k) for k in
                                   ("valence", "arousal", "energy",
                                    "emotion", "note", "description")}

    def _mood_feel(self) -> str:

        emotion = str((self._affect.get(SCOPE) or {}).get("emotion") or "")
        return emotion if emotion in _FACE_EMOTIONS else ""

    def avatar_settings(self) -> dict:
        store = self.app.store
        out = {}
        for key, (default, kind) in SETTINGS.items():
            value = store.user_setting(SCOPE, f"avatar.{key}", default)
            out[key] = _valid(value, default, kind)
        tts = self.app.registry.services.get("tts")
        voices = []
        if tts is not None and hasattr(tts, "voices"):
            voices = [{"key": k, "title": t} for k, t in tts.voices()]
        return {**out, "voices": voices, "model3d": self._model_path() is not None,
                "stt": bool(self.app.registry.services.get("stt")),
                "tts": tts is not None and bool(getattr(tts, "ready",
                                                        lambda: False)()),
                "desktop_alive": self._desktop_alive()}

    def avatar_settings_save(self, data: dict) -> dict:
        store = self.app.store
        for key, (default, kind) in SETTINGS.items():
            if key in data:
                store.set_user_setting(SCOPE, f"avatar.{key}",
                                       _valid(data[key], default, kind))
        if ("desktop_mode" in data or "avatar_kind" in data) and self._desktop_alive():
            self.desktop_stop()
            if self._desktop is not None:
                self._desktop.wait(timeout=5)
            self._desktop = None
        if "desktop" in data or "desktop_mode" in data or "avatar_kind" in data:
            self.desktop_sync()
        return self.avatar_settings()

    def _model_path(self) -> Path | None:

        path = Path(self.ctx.cfg.paths.home) / "avatar" / "eliza.vrm"
        return path if path.is_file() else None

    def avatar_moves(self) -> bytes | None:

        path = Path(self.ctx.cfg.paths.home) / "avatar" / "eliza-moves.js"
        try:
            return path.read_bytes() if path.is_file() else None
        except OSError:
            return None

    def avatar_model(self) -> bytes | None:
        path = self._model_path()
        try:
            return path.read_bytes() if path is not None else None
        except OSError:
            return None

    def _setting(self, key: str):
        default, kind = SETTINGS[key]
        return _valid(self.app.store.user_setting(SCOPE, f"avatar.{key}",
                                                  default), default, kind)

    def _model_alive(self) -> bool:
        at, ok = self._model_seen
        if time.time() - at < MODEL_CHECK_SEC:
            return ok
        models = self.app.registry.services.get("models")
        try:
            ok = bool(models.alive()) if models is not None else True
        except Exception as error:                       # noqa: BLE001
            self.log.debug("аватар: модель не ответила: %s", error)
            ok = False
        self._model_seen = (time.time(), ok)
        return ok

    @hook("avatar.act")
    def on_avatar_act(self, ev) -> None:
        if self._receive_layer(ev):
            return
        name = str(ev.get("act") or "").strip()
        if name:
            with self._acts_lock:
                self._act_seq += 1
                key = name.lower().replace("-", "_").strip()
                self._acts.append({"id": self._act_seq, "name": name,
                                   "emotion": _ACT_EMOTIONS.get(key, ""),
                                   "at": time.time()})
                self._legacy_layer(key,self._acts[-1]["at"])
                del self._acts[:-8]

    def avatar_poll(self) -> dict:

        self.avatar_seen = time.time()
        self._room.want(60)
        return self.avatar_state()

    def initiate(self, text: str) -> str:
        return self.initiate_tracked(text)

    def initiate_tracked(self, text: str, on_answer=None) -> str:
        """Only start a separate turn, leaving any running chat untouched."""
        started = self.chat_send(text, initiative=True, on_answer=on_answer)
        return str(started.get("job") or "")

    def avatar_state(self) -> dict:
        with self._jobs_lock:
            jobs = sorted(self._jobs.values(), key=lambda j: j["started"])
            running = [j for j in jobs if j["state"] == "running"]
            done = [j for j in jobs if j["state"] in ("done", "error")]
        job = running[-1] if running else None
        last = done[-1] if done else None

        flash = ""
        fresh = False
        if last is not None:
            finished = float(last.get("finished") or 0.0)
            fresh = not finished or time.time() - finished < REPLY_FEEL_SECONDS
            if fresh:
                if last["id"] not in self._feelings:
                    self._feelings[last["id"]] = (
                        "annoyed" if last["state"] == "error"
                        else reply_feel(last))
                flash = self._feelings[last["id"]]
            else:
                flash = self._feelings.get(last["id"], "")
        mood_feel = self._mood_feel()
        if fresh and flash:
            feel, intensity = flash, 1.0
        elif mood_feel:

            feel = mood_feel
            intensity = mood_intensity(self._affect.get(SCOPE))
        elif flash:
            feel, intensity = flash, 1.0
        else:
            feel, intensity = "neutral", 0.0
        heavy = ""
        try:
            from ely.core.heavy import holder
            heavy = holder(self.ctx.cfg.paths.home) or ""
        except Exception as error:                       # noqa: BLE001
            self.log.debug("аватар: тяжёлая задача не прочлась: %s", error)
        alive = self._model_alive()
        if job is not None:
            state = "working" if job.get("live_tool") else "thinking"
        elif heavy:
            state = "working"
        elif not alive:
            state = "sleeping"
        else:
            state = "idle"
        voice = self._setting("voice") or str(
            getattr(self.app.registry.services.get("tts"), "voice", "") or "")
        with self._acts_lock:
            act = next((a for a in reversed(self._acts) if time.time() - a["at"] < 15), None)
        sound = self._room.snapshot()
        fresh = time.time() - sound.pop("at", 0) < 5

        return {"body": self.avatar_layers(), "act": {"id": act["id"], "name": act["name"],
                         "emotion": act.get("emotion", "")} if act else None,
                "sound": sound if fresh else None,
                "own": bool((last or {}).get("initiative")),
                "state": state, "tool": str((job or {}).get("live_tool")
                                             or heavy or ""),
                "job": (job or {}).get("id", ""),
                "reply": (last or {}).get("id", ""),
                "reply_text": str((last or {}).get("text") or "")[:4000]
                if last and last["state"] == "done" else "",
                "emotion": feel, "task_state": state,
                "intensity": intensity,
                "mood": self._affect.get(SCOPE) or None,
                "model": alive, "voice": voice,
                "neco": voice == "neco-arc",
                "desktop_alive": self._desktop_alive()}

    def voice_listen(self, data: dict) -> dict:
        raw = str(data.get("audio") or "")
        if not raw:
            raise ValueError("пустая запись")
        try:
            audio = base64.b64decode(raw, validate=True)
        except ValueError:
            raise ValueError("запись повреждена") from None
        if len(audio) > WAV_MAX:
            raise ValueError("запись длиннее минуты — это уже не реплика")
        if audio[:4] != b"RIFF":
            raise ValueError("ждала WAV из панели")
        stt = self.app.registry.services.get("stt")
        if stt is None:
            raise ValueError("распознавание речи не поднято (плагин stt)")
        folder = Path(self.ctx.cfg.paths.home) / "tmp" / "voice"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"in-{int(time.time() * 1000)}.wav"
        path.write_bytes(audio)
        try:
            text = stt.transcribe(path, timeout=120.0)
        except Exception as error:                       # noqa: BLE001
            raise ValueError(f"не расслышала: {error}") from None
        finally:
            path.unlink(missing_ok=True)
        return {"text": text}

    def voice_say(self, data: dict) -> dict:
        tts = self.app.registry.services.get("tts")
        if tts is None or not tts.ready():
            raise ValueError("синтез речи не поднят (плагин tts)")
        parts = chunks_for_voice(str(data.get("text") or ""))
        if not parts:
            return {"id": "", "chunks": 0}
        job_id = f"v{int(time.time() * 1000):x}"
        job = {"id": job_id, "chunks": parts, "files": [None] * len(parts),
               "state": "running", "error": "", "created": time.time(),
               "cancel": False}
        with self._voice_lock:

            for old in self._voice_jobs.values():
                old["cancel"] = True
            self._voice_jobs[job_id] = job
            for old in sorted(self._voice_jobs.values(),
                              key=lambda j: j["created"])[:-VOICE_JOBS_KEEP]:
                self._voice_forget(old)
        voice = self._setting("voice")
        threading.Thread(target=self._voice_run, args=(job, voice),
                         daemon=True, name="webui-voice").start()
        return {"id": job_id, "chunks": len(parts)}

    def _voice_run(self, job: dict, voice: str) -> None:
        tts = self.app.registry.services.get("tts")
        try:
            for n, part in enumerate(job["chunks"]):
                if job["cancel"]:
                    break
                job["files"][n] = str(tts.speak(part, voice=voice))
            job["state"] = "stopped" if job["cancel"] else "done"
        except Exception as error:                       # noqa: BLE001
            self.log.warning("аватар: речь не собралась: %s", error)
            job.update(state="error", error=str(error)[:300])

    def _voice_forget(self, job: dict) -> None:
        job["cancel"] = True
        for name in job["files"]:
            if name:
                Path(name).unlink(missing_ok=True)
        self._voice_jobs.pop(job["id"], None)

    def voice_job(self, job_id: str) -> dict:
        job = self._voice_jobs.get(job_id)
        if job is None:
            raise ValueError("нет такой речи")
        return {"id": job_id, "state": job["state"], "error": job["error"],
                "chunks": len(job["chunks"]),
                "ready": [n for n, f in enumerate(job["files"]) if f],
                "text": job["chunks"]}

    def voice_audio(self, job_id: str, n: int) -> tuple[bytes, str] | None:
        job = self._voice_jobs.get(job_id)
        if job is None or not 0 <= n < len(job["files"]) \
                or not job["files"][n]:
            return None
        try:
            return Path(job["files"][n]).read_bytes(), "audio/ogg"
        except OSError:
            return None

    def voice_stop(self, data: dict) -> dict:
        with self._voice_lock:
            for job in self._voice_jobs.values():
                job["cancel"] = True
        return {"result": "замолчала"}

    def _desktop_alive(self) -> bool:
        proc = getattr(self, "_desktop", None)
        return proc is not None and proc.poll() is None

    def desktop_sync(self) -> None:

        with self._desktop_lock:
            want = bool(self._setting("desktop"))
            alive = self._desktop_alive()
            if want and not alive:
                self._desktop = self._desktop_spawn()
            elif not want and alive and self._desktop is not None:
                self._desktop.terminate()
                try:
                    self._desktop.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self._desktop.kill()
                self._desktop = None

    def _desktop_spawn(self) -> subprocess.Popen | None:
        env = dict(os.environ)
        if not (env.get("WAYLAND_DISPLAY") or env.get("DISPLAY")):
            self.log.warning("аватар: рабочего стола не видно (нет DISPLAY "
                             "и WAYLAND_DISPLAY у службы) — окно не поднять")
            return None
        if env.get("DISPLAY"):

            env["QT_QPA_PLATFORM"] = "xcb"
        log = Path(self.ctx.cfg.paths.home) / "desktop-avatar.log"
        try:
            with log.open("ab") as out:
                mode = self._setting("desktop_mode")
                if mode == "body" and self._model_path() is None:
                    mode = "window"
                return subprocess.Popen(
                    [sys.executable, str(DESKTOP), "--port", str(self.port),
                     "--mode", mode],
                    env=env, stdout=out, stderr=out, start_new_session=True)
        except OSError as error:
            self.log.warning("аватар: окно не поднялось: %s", error)
            return None

    def desktop_stop(self) -> None:
        room = getattr(self, "_room", None)
        if room is not None:
            room.stop()
        proc = getattr(self, "_desktop", None)
        if proc is not None and proc.poll() is None:
            proc.terminate()

def _valid(value, default, kind):
    if kind is bool:
        return bool(value) if isinstance(value, (bool, int)) else default
    if kind is int:
        try:
            return max(1, min(5, int(value)))
        except (TypeError, ValueError):
            return default
    if kind is str:
        return str(value or "")[:40]
    return value if value in kind else default
