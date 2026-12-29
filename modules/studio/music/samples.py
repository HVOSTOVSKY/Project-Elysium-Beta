"""Manage the sample and loop library."""
from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
import tempfile
import threading
import wave
from pathlib import Path

import numpy as np

from ely.core.studio_store import atomic_write

AUDIO = {".wav", ".mp3", ".ogg", ".flac", ".aiff", ".aif", ".m4a", ".opus"}
RATE = 44100
_KIT_LOCK = threading.Lock()

class Library:
    def __init__(self, home: Path):
        self.root = Path(home) / "music" / "samples"
        self.cache = Path(home) / "music" / "cache"

    def resolve(self, rel: str) -> Path:
        """Reject absolute paths and parent traversal outside the library."""
        rel = str(rel or "").strip()
        path = (self.root / rel).resolve()
        if Path(rel).is_absolute() or not path.is_relative_to(self.root.resolve()) or not path.is_file():
            raise ValueError(f"нет такого сэмпла: {rel}")
        if path.suffix.lower() not in AUDIO:
            raise ValueError(f"не звук: {rel}")
        return path

    def tree(self) -> list[dict]:
        """List files with folder names for the browser and Eliza."""
        self.ensure_resources()
        out = []
        base = self.root.resolve()
        for path in sorted(self.root.rglob("*")):
            if path.suffix.lower() in AUDIO and path.is_file() and path.resolve().is_relative_to(base):
                rel = path.relative_to(self.root).as_posix()
                out.append({"path": rel, "folder": path.relative_to(self.root).parent.as_posix(),
                            "name": path.stem, "kb": path.stat().st_size // 1024})
        return out

    def save(self, name: str, data: bytes, folder: str = "Мои") -> str:
        clean = re.sub(r"[^\w .()-]+", "_", Path(name).name) or "sample.wav"
        ext = Path(clean).suffix
        clean = Path(clean).stem[:80 - len(ext)] + ext
        if Path(clean).suffix.lower() not in AUDIO:
            raise ValueError("это не звук (wav, mp3, ogg, flac, aiff, m4a)")
        folder = re.sub(r"[^\w -]+", "", folder)[:40] or "Мои"
        target = self.root / folder / clean
        if self.root.is_symlink() or not target.resolve().is_relative_to(self.root.resolve()):
            raise ValueError("Путь за пределами библиотеки")
        atomic_write(target, data)
        return target.relative_to(self.root).as_posix()

    def import_soundtrack(self, video: Path, folder: Path) -> Path:
        if folder != self.root.resolve() / "Студии" or folder.resolve() != folder:
            raise ValueError("Папка должна принадлежать библиотеке сэмплов")
        if not shutil.which("ffmpeg"):
            raise ValueError("Для извлечения звука нужен ffmpeg")
        folder.mkdir(exist_ok=True, parents=True)
        target = folder / f"{video.stem}-audio.wav"
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            audio = Path(tmp) / "audio.wav"
            process = subprocess.run(
                ["ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", "file",
                 "-format_whitelist", "mov,matroska,webm,avi", "-i", str(video),
                 "-map", "0:a:0", "-vn", "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le",
                 str(audio)], capture_output=True, timeout=300)
            if process.returncode or not audio.is_file():
                raise ValueError("Не удалось извлечь дорожку. Проверь, есть ли в видео звук.")
            audio.replace(target)
        return target

    def load(self, rel: str) -> tuple[np.ndarray, int]:
        """Decode a sample into an (N, 2) float32 stereo array and sample rate."""
        path = self.resolve(rel)
        wav = path
        if path.suffix.lower() != ".wav" or not _plain_wav(path):
            info = path.stat()
            version = (path, info.st_mtime_ns, info.st_ctime_ns, info.st_ino, info.st_size)
            key = hashlib.sha1(str(version).encode()).hexdigest()[:16]
            wav = self.cache / f"{key}.wav"
            if not wav.exists():
                self.cache.mkdir(parents=True, exist_ok=True)
                if not shutil.which("ffmpeg"):
                    raise ValueError("нужен ffmpeg, чтобы прочесть этот формат")
                with tempfile.TemporaryDirectory(dir=self.cache) as tmp:
                    converted = Path(tmp) / "converted.wav"
                    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(path),
                                    "-ac", "2", "-ar", str(RATE), "-sample_fmt", "s16",
                                    str(converted)], check=True, timeout=120)
                    converted.replace(wav)
        with wave.open(str(wav), "rb") as w:
            rate, channels, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
            raw = w.readframes(w.getnframes())
        kind = {1: "u1", 2: "<i2", 4: "<i4"}.get(width)
        if kind is None:
            raise ValueError("WAV с непривычной разрядностью")
        data = np.frombuffer(raw, dtype=kind).astype(np.float32)
        if width == 1:
            data -= 128
        data /= float(2 ** (8 * width - 1))
        frames = data.reshape(-1, channels)
        if channels == 1:
            frames = np.repeat(frames, 2, axis=1)
        return frames[:, :2], rate

    def ensure_resources(self) -> None:
        from .factory_samples import ensure_factory

        with _KIT_LOCK:
            self.ensure_kit()
        ensure_factory(self.root)

    def ensure_kit(self) -> None:
        kit = self.root / "Элиза-кит"
        if (kit / ".готово").exists():
            return
        from .patch import FACTORY
        from .synth import _drum, write_wav
        from .voice import patch_voice
        rng = np.random.default_rng(11)
        drums = {"Бочка": 36, "Малый": 38, "Хлопок": 39, "Хэт закрытый": 42,
                 "Хэт открытый": 46, "Тарелка": 49, "Том низкий": 41, "Том высокий": 48}
        for name, pitch in drums.items():
            mono = _drum(pitch, 110, rng)
            write_wav(kit / "Ударные" / f"{name}.wav", np.stack([mono, mono], axis=1) * 0.9)
        for name, (preset, pitch) in {"Саб C": ("Саб", 36), "Пульк C": ("Пульк", 60),
                                      "Колокол C": ("Колокол", 72), "Рис-бас C": ("Рис-бас", 36)}.items():
            note = patch_voice(FACTORY[preset], pitch, 0.6, 100, 120.0)
            write_wav(kit / "Звуки" / f"{name}.wav", note / (np.abs(note).max() or 1) * 0.9)

        beat = 0.5 * RATE
        for name, pattern in {
            "Луп бит 120": [(0, 36), (0, 42), (1, 42), (2, 38), (2, 42), (3, 42), (3.5, 36)],
            "Луп хаус 120": [(0, 36), (0.5, 42), (1, 36), (1, 39), (1.5, 42), (2, 36),
                             (2.5, 42), (3, 36), (3, 39), (3.5, 46)],
        }.items():
            loop = np.zeros((int(beat * 8), 2), dtype=np.float32)
            for bar in (0, 4):
                for at, pitch in pattern:
                    hit = _drum(pitch, 105, rng)
                    i = int((bar + at) * beat)
                    end = min(len(loop), i + len(hit))
                    loop[i:end] += hit[:end - i, None]
            write_wav(kit / "Лупы" / f"{name}.wav", loop / (np.abs(loop).max() or 1) * 0.9)
        (kit / ".готово").write_text("1", "utf-8")

def _plain_wav(path: Path) -> bool:
    try:
        with wave.open(str(path), "rb") as w:
            return w.getsampwidth() in (1, 2, 4) and w.getcomptype() == "NONE"
    except (wave.Error, EOFError, OSError):
        return False
