'Live speech with ZONOS3 and voice replies with CosyVoice3.'
from __future__ import annotations

import logging
import math
import re
import subprocess
import uuid
from pathlib import Path
from typing import NamedTuple

from ely.core import quiet
from ely.core.narration import EXTRAS
from ely.i18n import pack, profile_locale
from ely.kernel import Context, Manifest, Plugin, hook, tool

from .cosyvoice import CosyVoiceEngine
from .moods import MOOD_IDS, controls_for, split_moods, strip_moods
from .references import zonos_folder
from .zonos import ZonosEngine, ZonosError

_log = logging.getLogger("ely.tts.plugin")
MAX_CHARS = 20_000
ZONOS_CHUNK = 300


def _labels(service):
    cfg = getattr(getattr(service, "ctx", None), "cfg", None)
    return pack(profile_locale(cfg) if cfg is not None else "ru")["speech"]


class Voice(NamedTuple):
    title: str
    zvoice: str

VOICES = {"элиза-живой": Voice("Элиза — живой голос (с настроением)", "eliza")}
DEFAULT_VOICE = "элиза-живой"

class TTSError(RuntimeError):
    """A speech request could not be rendered."""

_VOICE = (r"(?<!не )(?:голосом|голосов(?:ое|ым|ого|ую|ухой|уху|ушку|ушкой)"
          r"|гс|вслух|аудио\w*)")
ASKS_VOICE = re.compile(
    r"(?<![а-яё])(?:ответь|ответишь|скажи|расскажи|прочитай|прочти|пришли|"
    r"запиши|отправь|скинь|начитай|продиктуй|повтори|можешь|давай|сделай|"
    r"передай|поздравь|пожелай|запишешь|отправишь|пришлёшь|пришлешь)"
    rf"(?![а-яё])[^.?!\n]{{0,40}}(?<![а-яё]){_VOICE}(?![а-яё])"
    r"|(?<![а-яё])озвучь|(?<![а-яё])голосом,?\s+пожалуйста", re.I)

_NO_VOICE = re.compile(
    r"\b(?:не\s+(?:озвуч\w*|голосом|отправляй|присылай|высылай)|без\s+(?:отправки|озвучки|голоса)|"
    r"только\s+(?:текстом|текст|локально|в\s+файл)|локально\b|в\s+чат\s+не\s+надо)\b", re.I)
_TRANSCRIPT = re.compile(
    r"\b(?:расшифр\w*|транскри\w*|распозна\w*|распознай|перев\w+.{0,40}\bв\s+текст)\b", re.I)
_EXPLICIT_REPLY = re.compile(
    r"\b(?:(?:ответь|отправь|пришли|скажи|прочитай)\s+(?:мне\s+)?(?:голосом|голосовое|вслух)|озвучь)\b", re.I)


_REQUEST = re.compile(
    r"\b(?:(?:reply|answer|respond|send)(?: me)? (?:by voice|in audio|(?:a )?voice (?:note|message))"
    r"|read (?:this|it) aloud)\b|音声で(?:答え|返信|返事)|(?:用)?语音(?:回复|回答)", re.I)
_DECLINE = re.compile(
    r"\b(?:text only|only text|no (?:audio|voice)|(?:don't|do not|never|don’t) (?:reply|send|read|respond|answer)"
    r"|transcribe|transcription)\b|(?:文字|テキスト)だけ|音声で.{0,8}(?:ない|不要)|文字起こし"
    r"|(?:不要|不用|别)(?:用)?语音|只(?:用|发)?文字|转文字", re.I)


def skip_voice_reply(text: str) -> bool:
    """Transcription requests default to text even in a voice conversation."""
    return bool(_DECLINE.search(text) or _NO_VOICE.search(text) or (_TRANSCRIPT.search(text) and not _EXPLICIT_REPLY.search(text)))


def asks_voice(text: str) -> bool:
    return bool(ASKS_VOICE.search(text or "") or _REQUEST.search(text or "")) and not skip_voice_reply(text)


def _audio_duration(path: Path) -> float:
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True, timeout=15)
    try:
        duration = float(probe.stdout)
    except ValueError:
        duration = 0.0
    if probe.returncode or not math.isfinite(duration) or duration <= 0:
        raise TTSError("Could not verify the audio track or duration.")
    return duration


_CODE = re.compile(r"```.*?(?:```|\Z)", re.S)
_SENTENCE = re.compile(r"[.!?…](?=\s|$)|[。！？]")
_BREAK = re.compile(r"[,;:，、；：]|\s")


def _spoken_body(text: str) -> str:
    """Remove non-narrative content before splitting on any emotion tags."""
    body = EXTRAS.split(_CODE.sub(" ", text or ""), maxsplit=1)[0].strip()
    if len(body) > MAX_CHARS:
        raise ValueError(f"Speech input exceeds {MAX_CHARS} characters")
    return body


def speakable(text: str) -> str:
    """Preserve speech punctuation while removing markup, URLs and internal fields."""
    text = strip_moods(_spoken_body(text))
    text = re.sub(r"https?://[^\s。！？、，]+", " ", text)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"[*_#>|~]+", " ", text)
    text = re.sub(r"[^\w\s.,!?;:«»\"'()—–…。！？、，：；「」『』（）“”‘’ー-]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def speech_chunks(text: str, first: int, rest: int) -> list[str]:
    """Prefer sentence and word boundaries, retaining every non-space character."""
    if min(first, rest) < 1:
        raise ValueError("Speech chunk lengths must be positive")
    parts: list[str] = []
    start = 0
    while start < len(text):
        if text[start].isspace():
            start += 1
            continue
        end = min(len(text), start + (rest if parts else first))
        if end < len(text):
            for boundary in (_SENTENCE, _BREAK):
                matches = list(boundary.finditer(text, start, end + 1))
                cuts = [m.end() for m in matches if m.end() <= end]
                if cuts:
                    end = cuts[-1]
                    break
        parts.append(text[start:end].rstrip())
        start = end
    return parts


def zonos_parts(text: str) -> list[str]:
    return speech_chunks(text, ZONOS_CHUNK, ZONOS_CHUNK)


class TTSPlugin(Plugin):
    manifest = Manifest(name="tts", version="0.3.0", provides=["service:tts"])

    def setup(self, ctx: Context) -> None:
        self.ctx, self.log = ctx, ctx.log
        self.app = None
        raw = getattr(ctx.cfg, "tts", None) or {}
        home = Path(ctx.cfg.paths.home)
        self.out = Path(str(raw.get("out") or home / "media" / "tts")).expanduser()
        self.voices_dir = zonos_folder(home, raw)
        self.voice = str(raw.get("voice") or DEFAULT_VOICE)
        if self.voice not in VOICES:
            self.voice = DEFAULT_VOICE
        self.mood_prosody = bool(raw.get("mood_prosody", True))
        self.zonos = ZonosEngine(
            Path(str(raw.get("zonos_root") or home / "engines" / "zonos3" / "servers" / "ggml")).expanduser(),
            self.voices_dir, self.log, idle_sec=float(raw.get("zonos_idle_sec", 600.0)))
        self.cosy = CosyVoiceEngine(home, self.log, options=raw)

    def _affect_snapshot(self) -> dict | None:
        app = self.app
        if app is None or not self.mood_prosody:
            return None
        try:
            entry = app.registry.plugins.get("affect")
            plug = getattr(entry, "instance", None) if entry else None
            if plug is None or not getattr(plug, "enabled", True):
                return None
            return plug.snapshot("default")
        except Exception as fault:                      # noqa: BLE001 - Keep the voice available if mood inference fails
            quiet.warn(_log, "plugin._affect_snapshot: %s", fault)
            return None

    def ready(self) -> bool:
        return self.zonos.available() and bool(self.voices())

    def health(self) -> tuple[bool, str]:
        labels = _labels(self)
        if not self.ready():
            return False, labels["setup"]
        state = labels["ready" if self.zonos.alive() else "unloaded"]
        return True, f"ZONOS3 · {labels['voice']} · {state}"

    def teardown(self) -> None:
        self.zonos.stop()
        self.cosy.stop()

    def usable(self, key: str) -> bool:
        spec = VOICES.get(key)
        return bool(spec and self.zonos.available()
                    and self.zonos.voice_file(spec.zvoice) is not None)

    def voices(self) -> list[tuple[str, str]]:
        return [(key, _labels(self)["voice"]) for key in VOICES if self.usable(key)]

    def moods(self) -> list[tuple[str, str]]:
        labels = _labels(self)["moods"]
        return [(key, labels[name]) for name, key in MOOD_IDS.items()]

    def mood_voices(self) -> list[str]:
        return [key for key in VOICES if self.usable(key)]

    @staticmethod
    def mood_segments(text: str, default: str = "") -> list[tuple[str, str]]:
        return split_moods(_spoken_body(text), default)

    def set_voice(self, key: str) -> bool:
        if not self.usable(key):
            return False
        self.voice = key
        return True

    def clones(self) -> bool:
        return self.zonos.available()

    def end_sample(self, sample: Path) -> None:
        self.zonos.end_sample(sample)

    def speak(self, text: str, voice: str = "", timeout: float = 300.0,
              mood: str = "", sample: Path | None = None,
              tune: dict[str, float] | None = None, sample_last: bool = True) -> Path:
        if sample is not None and not self.clones():
            raise TTSError(_labels(self)["sample"])
        if sample is None and not self.ready():
            raise TTSError(_labels(self)["setup"])
        segments = [(m, speakable(piece)) for m, piece in self.mood_segments(text, mood)]
        segments = [(m, piece) for m, piece in segments if piece]
        if not any(piece for _m, piece in segments):
            raise TTSError(_labels(self)["empty"])
        key = voice or self.voice
        if not self.usable(key) and sample is None:
            raise TTSError(_labels(self)["invalid_voice"].format(key=key))
        self.out.mkdir(parents=True, exist_ok=True)
        stem = self.out / f"say-{uuid.uuid4().hex}"
        wav = stem.with_suffix(".wav")
        snap = self._affect_snapshot()
        parts = [(part, controls_for(m, snap, part))
                 for m, piece in segments for part in zonos_parts(piece)]
        try:
            if sample is not None:
                self.zonos.say(parts, "", wav, timeout, sample=sample,
                               tune=tune, sample_last=sample_last)
            else:
                self.zonos.say(parts, VOICES[key].zvoice, wav, timeout, tune=tune)
        except ZonosError as error:
            raise TTSError(str(error)) from None
        ogg = stem.with_suffix(".ogg")
        done = subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav), "-c:a",
             "libopus", "-b:a", "64k", "-application", "audio", str(ogg)],
            capture_output=True, text=True, timeout=120)
        wav.unlink(missing_ok=True)
        if done.returncode != 0 or not ogg.is_file():
            raise TTSError(_labels(self)["encode"].format(error=done.stderr[:200]))
        return ogg

    def speak_reply(self, text: str, mood: str = "") -> Path:
        """Use CosyVoice3 for replies and speak() for live speech."""
        segments = [(key, speakable(piece)) for key, piece in self.mood_segments(text, mood)]
        plain = " ".join(piece for _, piece in segments if piece)
        if not plain:
            raise TTSError(_labels(self)["empty"])
        self.out.mkdir(parents=True, exist_ok=True)
        stem = self.out / f"say-{uuid.uuid4().hex}.ogg"
        self.cosy.models = self.app.registry.services.get("models") if self.app else None
        styles = {key for key, piece in segments if piece}
        style = next(iter(styles)) if len(styles) == 1 else ""
        return self.cosy.speak(plain, stem, mood=style)

    VOICE_HINT = (
        "[The user requested a voice reply. The client handles audio delivery. "
        "Write the words to speak in the conversation language, without links or markup. "
        "Do not send a second recording.]\n"
    )

    @hook("turn.start", priority=9)
    def hint_voice(self, ev) -> None:
        text = str(ev.get("text") or "")
        if "[Служебно" in text[:400] or str(ev.get("session") or "").startswith("will-"):
            return
        if not (self.ready() or self.cosy.available()) or not asks_voice(text) or text.startswith(self.VOICE_HINT):
            return
        ev.data["text"] = self.VOICE_HINT + text

    @tool("Synthesize speech from text with optional mood. Send the result only if requested.")
    def say_aloud(self, text: str, mood: str = "", send: bool = True) -> str:
        from ely.core.scope import current_scope
        labels = _labels(self)
        ctx = self.ctx
        if not isinstance(send, bool):
            return labels["invalid_save"]
        try:
            path = self.speak_reply(text, mood=mood)
            if not send:
                try:
                    duration = _audio_duration(path)
                except TTSError:
                    return labels["failed"].format(error=labels["audio_error"])
                return labels["saved"].format(path=path, duration=duration)
        except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as error:
            return labels["failed"].format(error=error)
        if ctx is None or self.ctx is not ctx:
            return labels["unsent"].format(path=path)
        event = ctx.bus.emit("media.ready", paths=[str(path)],
                                  source="tts", scope=current_scope(),
                                  hook_timeout=30.0)
        sent = int(event.get("delivered", 0)) if event is not None else 0
        return labels["sent"] if sent else labels["unsent"].format(path=path)
