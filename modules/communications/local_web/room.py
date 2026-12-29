"""Identify what is playing through the speakers."""

from __future__ import annotations

import re
import subprocess
import threading
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np

RATE, HOP, WIN = 11025, 256, 512
FPS = RATE / HOP
SPAN = int(6 * FPS)
MUSIC_APPS = re.compile(r"spotify|yandex|music|strawberry|elisa|rhythmbox|audacious|"
                        r"clementine|vlc|mpv|deadbeef|amarok|cmus|lollypop", re.I)
VIDEO_URL = re.compile(r"youtube\.com/watch|youtu\.be/|twitch\.tv|vk\.com/video|"
                       r"kinopoisk|rutube|netflix|crunchyroll|anilib|animego", re.I)

def onset_envelope(samples: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Convert audio in the range [-1, 1] to frame levels and a transient envelope."""
    import numpy as np

    n = (len(samples) - WIN) // HOP + 1
    if n <= 1:
        return np.zeros(0), np.zeros(0)
    idx = np.arange(WIN)[None, :] + HOP * np.arange(n)[:, None]
    frames = samples[idx] * np.hanning(WIN)
    rms = np.sqrt(np.mean(frames ** 2, axis=1))
    spec = np.log1p(40 * np.abs(np.fft.rfft(frames, axis=1)))
    flux = np.r_[0, np.maximum(0, np.diff(spec, axis=0)).sum(1)]
    return rms, flux

def analyze(rms: np.ndarray, flux: np.ndarray) -> dict:
    """Estimate musical activity, tempo and speech likelihood from a window of envelopes."""
    import numpy as np

    if len(flux) < FPS * 3:
        return {"music": False, "bpm": 0.0, "pulse": 0.0, "speech": False, "level": 0.0}
    level = float(np.clip(np.sqrt(np.mean(rms ** 2)) * 6, 0, 1))
    loud = rms > max(1e-4, np.median(rms) * .3)
    gaps = 1 - float(loud.mean())
    env = flux - flux.mean()
    ac = np.correlate(env, env, mode="full")[len(env) - 1:]
    ac = ac / max(ac[0], 1e-9)
    lo, hi = int(FPS * 60 / 180), int(FPS * 60 / 60)
    lag = lo + int(np.argmax(ac[lo:hi + 1]))
    pulse = float(ac[lag])

    if 60 * FPS / lag < 80:
        # For an odd period the second beat may land on either adjacent frame.
        half = max((lag // 2, (lag + 1) // 2), key=lambda i: ac[i])
        if half >= lo and ac[half] > pulse * .6:
            lag = half
            pulse = float(ac[lag])
    left, right = ac[lag - 1], ac[lag + 1]
    curvature = 2 * pulse - left - right
    offset = .5 * (right - left) / curvature if curvature > 0 else 0.
    bpm = 60 * FPS / (lag + max(-.5, min(.5, offset)))

    loudness = rms - rms.mean()
    spec = np.abs(np.fft.rfft(loudness * np.hanning(len(loudness))))
    freqs = np.fft.rfftfreq(len(loudness), 1 / FPS)
    band = (freqs > 2.5) & (freqs < 6.5)
    syll = float(spec[band].sum() / max(spec[(freqs > .5) & (freqs < 15)].sum(), 1e-9))
    music = level > .03 and pulse > .32 and gaps < .3
    speech = level > .03 and not music and (syll > .3 or gaps > .25)
    return {"music": bool(music), "bpm": round(float(bpm), 1), "pulse": round(pulse, 3),
            "speech": bool(speech), "level": round(level, 3)}

class RoomEars:
    """Stream parec audio into envelopes and state, polling MPRIS every three seconds."""

    def __init__(self, log) -> None:
        self.log = log
        self.lock = threading.Lock()
        self.state: dict = {"music": False, "speech": False, "video": False, "bpm": 0.0,
                            "beat_at": 0.0, "level": 0.0, "title": "", "at": 0.0}
        self.available = True
        self.wanted = 0.0
        self.thread: threading.Thread | None = None
        self.proc: subprocess.Popen | None = None
        self.media = {"video": False, "music_app": False, "title": ""}

    def want(self, seconds: float = 60) -> None:
        """Keep the on-demand audio stream active while the avatar remains visible."""
        if not self.available:
            return
        self.wanted = time.time() + seconds
        if self.thread is None or not self.thread.is_alive():
            self.thread = threading.Thread(target=self._run, daemon=True, name="room-ears")
            self.thread.start()

    def snapshot(self) -> dict:
        with self.lock:
            return dict(self.state)

    def stop(self) -> None:
        self.wanted = 0
        if self.proc is not None:
            self.proc.kill()

    def _run(self) -> None:
        try:
            import numpy as np
        except (ImportError, OSError):
            self.available = False
            self.log.info("Анализ звука отключён, NumPy недоступен")
            return
        try:
            self.proc = subprocess.Popen(
                ["parec", "-d", "@DEFAULT_MONITOR@", "--rate", str(RATE), "--channels", "1",
                 "--format", "s16le", "--latency-msec", "60"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError as fault:
            self.log.warning("уши комнаты: parec не запустился: %s", fault)
            return
        buf = np.zeros(0, np.float32)
        rms_hist, flux_hist = np.zeros(0), np.zeros(0)
        last_media = 0.0
        stream = self.proc.stdout
        try:
            while time.time() < self.wanted and stream is not None:
                raw = stream.read(HOP * 2 * 8)
                if not raw:
                    break
                buf = np.concatenate([buf, np.frombuffer(raw, "<i2").astype(np.float32) / 32768])
                take = (len(buf) - WIN) // HOP * HOP
                if take <= 0:
                    continue
                rms, flux = onset_envelope(buf[:take + WIN])
                buf = buf[take:]
                rms_hist = np.r_[rms_hist, rms][-SPAN:]
                flux_hist = np.r_[flux_hist, flux][-SPAN:]
                got = analyze(rms_hist, flux_hist)
                now = time.time()
                if now - last_media > 3:
                    last_media = now
                    self.media = self._media()
                beat_at = self.state["beat_at"]
                if got["music"] and got["bpm"]:

                    k = int(np.argmax(flux_hist[-int(FPS * 60 / got["bpm"]):]))
                    beat_at = now - (int(FPS * 60 / got["bpm"]) - 1 - k) / FPS
                music = got["music"] or (self.media["music_app"] and got["level"] > .03)
                with self.lock:
                    self.state.update(got, music=bool(music), beat_at=beat_at, at=now,
                                      video=bool(self.media["video"] and got["level"] > .02),
                                      title=self.media["title"])
        finally:
            if self.proc is not None:
                self.proc.kill()
                self.proc = None
            with self.lock:
                self.state.update(music=False, speech=False, video=False, level=0.0)

    @staticmethod
    def _media() -> dict:
        """Distinguish a music player from browser video using MPRIS."""
        out = {"video": False, "music_app": False, "title": ""}
        try:
            names = subprocess.run(["qdbus6"], capture_output=True, text=True, timeout=3).stdout
        except (OSError, subprocess.SubprocessError):
            return out
        for name in (n.strip() for n in names.splitlines()):
            if not name.startswith("org.mpris.MediaPlayer2."):
                continue
            try:
                status = subprocess.run(
                    ["qdbus6", name, "/org/mpris/MediaPlayer2",
                     "org.mpris.MediaPlayer2.Player.PlaybackStatus"],
                    capture_output=True, text=True, timeout=3).stdout.strip()
                if status != "Playing":
                    continue
                meta = subprocess.run(
                    ["qdbus6", name, "/org/mpris/MediaPlayer2",
                     "org.mpris.MediaPlayer2.Player.Metadata"],
                    capture_output=True, text=True, timeout=3).stdout
            except (OSError, subprocess.SubprocessError):
                continue
            title = re.search(r"xesam:title:\s*(.+)", meta)
            url = re.search(r"xesam:url:\s*(\S+)", meta)
            out["title"] = (title.group(1).strip() if title else "")[:120]
            if MUSIC_APPS.search(name):
                out["music_app"] = True
            if url and VIDEO_URL.search(url.group(1)) or re.search(r"chrom|firefox|brave|vivaldi|opera", name) and not out["music_app"]:
                out["video"] = True
        return out
