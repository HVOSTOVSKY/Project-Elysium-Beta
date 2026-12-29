"""Render local speech into individual WAV files."""

import re
import subprocess
import sys
import uuid
import wave
from pathlib import Path

from ely.kernel import Plugin, Risk, hook, tool

from .advanced import DEFAULT_VOICE as DEFAULT_VOICE
from .advanced import VOICES as VOICES
from .advanced import TTSError as TTSError
from .advanced import TTSPlugin
from .advanced import asks_voice as asks_voice
from .advanced import skip_voice_reply as skip_voice_reply
from .advanced import speakable as speakable
from .advanced import speech_chunks as speech_chunks
from .advanced import zonos_parts as zonos_parts


class Voice(Plugin):
    asks_voice = staticmethod(asks_voice)
    skip_voice_reply = staticmethod(skip_voice_reply)

    def setup(self, ctx):
        self.ctx = ctx
        self.opts = ctx.cfg.raw_sections.get("tts", {})
        self.lang = ctx.cfg.locale
        self.root = self.out = ctx.home / "speech"
        self.app = None
        self._reader = None
        self.advanced = None
        self.engine = self.opts.get("engine", "espeak-ng")
        self.voice = (
            self.opts.get("voice")
            or {"en": "en-us", "ru": "ru", "zh": "cmn", "ja": "ja"}[self.lang]
        )
        if self.engine == "zonos":
            self.advanced = TTSPlugin()
            self.advanced.setup(ctx)
            self.out = self.advanced.out
            self.voice = self.advanced.voice

    def voices(self):
        return self.advanced.voices() if self.advanced else [(self.voice, self.voice)]

    def ready(self):
        import shutil

        if self.advanced:
            return self.advanced.ready()
        if self.engine == "espeak-library":
            from importlib.util import find_spec

            return find_spec("espeakng_loader") is not None
        return bool(shutil.which("piper" if self.engine == "piper" else "espeak-ng"))

    def usable(self, key):
        return (
            self.advanced.usable(key)
            if self.advanced
            else self.ready() and key == self.voice
        )

    def set_voice(self, key):
        if not self.advanced:
            return self.usable(key)
        if not self.advanced.set_voice(key):
            return False
        self.voice = key
        return True

    def moods(self):
        return self.advanced.moods() if self.advanced else []

    def mood_voices(self):
        return self.advanced.mood_voices() if self.advanced else []

    def mood_segments(self, text, default=""):
        return (
            self.advanced.mood_segments(text, default)
            if self.advanced
            else [(default, text)]
        )

    def clones(self):
        return bool(self.advanced and self.advanced.clones())

    def end_sample(self, sample):
        if self.advanced:
            self.advanced.end_sample(sample)

    def health(self):
        return self.advanced.health() if self.advanced else (self.ready(), self.engine)

    def teardown(self):
        self._reader = None
        if self.advanced:
            self.advanced.teardown()

    def speak(self, text, voice="", **kwargs):
        if self.advanced:
            self.advanced.app = self.app
            return self.advanced.speak(text, voice, **kwargs)
        if kwargs.get("sample"):
            raise ValueError("Select a voice engine that supports samples")
        return self.synthesize(text)

    def speak_reply(self, text, mood=""):
        if self.advanced and self.advanced.cosy.available():
            self.advanced.app = self.app
            return self.advanced.speak_reply(text, mood)
        return self.speak(text if self.advanced else speakable(text), mood=mood)

    def reply_ready(self):
        return bool(self.advanced and self.advanced.cosy.available()) or self.ready()

    @hook("turn.start", priority=9)
    def hint_voice(self, ev):
        if self.advanced:
            self.advanced.hint_voice(ev)

    @tool("Render and verify local audio. Only set send=true for an explicit request in the current chat.", risk=Risk.WRITE)
    def say_aloud(self, text: str, mood: str = "", send: bool = False) -> str:
        return TTSPlugin.say_aloud(self, text, mood, send)

    def _espeak_reading(self, text):
        """Use Japanese readings so eSpeak does not spell out Unicode character names."""
        if self.lang != "ja" or not re.search(r"[㐀-䶿一-鿿々]", text):
            return text
        if self._reader is None:
            try:
                from janome.tokenizer import Tokenizer
            except ImportError as error:
                raise TTSError("漢字の読み上げには Janome が必要です。") from error
            self._reader = Tokenizer()
        return "".join(
            token.phonetic if token.phonetic and token.phonetic != "*" else token.surface
            for token in self._reader.tokenize(text)
        )

    def synthesize(self, text):
        if self.advanced:
            return self.speak(text)
        if (
            not isinstance(text, str)
            or "\0" in text
            or not 0 < len(text.strip()) <= 10000
        ):
            raise ValueError("text")
        if self.engine in {"espeak-ng", "espeak-library"}:
            text = self._espeak_reading(text)
        self.root.mkdir(parents=True, exist_ok=True)
        out = self.root / (uuid.uuid4().hex + ".wav")
        if self.opts.get("engine") == "piper":
            model = Path(self.opts["model"]).expanduser().resolve(strict=True)
            command = ["piper", "--model", str(model), "--output_file", str(out)]
        elif self.engine == "espeak-library":
            command = [
                sys.executable,
                "-I",
                "-B",
                str(Path(__file__).with_name("espeak_worker.py")),
                self.voice,
                str(out),
            ]
        elif self.engine == "espeak-ng":
            command = [
                "espeak-ng",
                "-v",
                self.voice,
                "-b",
                "1",
                "-w",
                str(out),
                "--stdin",
            ]
        else:
            raise ValueError("Unsupported speech synthesis engine")
        try:
            subprocess.run(
                command,
                input=text.encode(),
                check=True,
                capture_output=True,
                timeout=300,
            )
            with wave.open(str(out)) as f:
                if not f.getnframes():
                    raise ValueError("empty speech")
        except BaseException:
            out.unlink(missing_ok=True)
            raise
        return out
