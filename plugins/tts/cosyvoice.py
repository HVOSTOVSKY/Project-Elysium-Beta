"""CosyVoice3 synthesis for replies and studio recordings."""
from __future__ import annotations

import os
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ely import hardware
from ely.core.heavy import heavy_job
from ely.core.jsonworker import JsonWorker
from ely.core.vram import VramLoan

from .references import cosy_reference

GPU_FREE_MB = 6000
DEFAULT_PROMPT = ("Привет, Таня. Опять до ночи сидишь? Ладно, рассказывай, "
                  "что у нас сегодня, я никуда не тороплюсь.")

INSTRUCTIONS = {
    "спокойно": "Speak calmly and evenly with a relaxed pace.",
    "нежно": "Speak tenderly and warmly.",
    "мило": "Speak sweetly and playfully.",
    "радостно": "Speak with a happy, warm tone.",
    "игриво": "Speak playfully with a light teasing tone.",
    "грустно": "Speak with a sad, subdued tone.",
    "устало": "Speak with a tired, low-energy tone.",
    "сердито": "Speak with an angry, firm tone.",
    "испуганно": "Speak with a frightened, anxious tone.",
    "растерянно": "Speak with a confused, uncertain tone.",
    "удивлённо": "Speak with surprise and sudden curiosity.",
    "смущённо": "Speak with an embarrassed, shy tone.",
    "шёпотом": "Whisper softly.",
    "громко": "Speak loudly and energetically.",
}

def delivery(tune: dict | None, mood: str) -> dict:

    speed = max(0.5, min(2.0, float((tune or {}).get("tempo", 1.0) or 1.0)))
    instructions = [INSTRUCTIONS[mood]] if mood in INSTRUCTIONS else []
    expressive = float((tune or {}).get("expressive", 3.0) or 3.0)
    if expressive <= 1.5:
        instructions.append("Keep the intonation restrained and nearly neutral.")
    elif expressive >= 4.0:
        instructions.append("Use rich, expressive intonation with stronger emotional dynamics.")
    return {"speed": speed, "instruction": " ".join(instructions)}

class CosyVoiceError(RuntimeError):
    pass

def free_vram_mb() -> int | None:
    return hardware.nvidia_free_mb()

class CosyVoiceEngine:
    def __init__(self, home: Path, log: Any, *, free_vram: Callable[[], int | None] = free_vram_mb,
                 models: Any = None, worker: Any = None, options=None) -> None:
        self.home = home
        self.root = home / "engines" / "CosyVoice"
        self.model = home / "models" / "tts" / "Fun-CosyVoice3-0.5B"
        self.python = home / "venvs" / "cosyvoice" / "bin" / "python"

        settings = options or {}
        self.root = Path(settings.get("cosy_root") or self.root).expanduser()
        self.python = Path(settings.get("cosy_python") or self.python).expanduser()
        self.model = Path(settings.get("cosy_model") or self.model).expanduser()
        self.reference, self.prompt = cosy_reference(home, self.root, settings, DEFAULT_PROMPT)
        self.log = log
        self.models = models
        self.free_vram = free_vram
        self._worker = worker
        self._worker_device = "cpu" if worker is not None else ""

    def available(self) -> bool:
        # Validate before acquiring a VRAM loan, including after a mount change.
        files = (self.root / "cosyvoice" / "cli" / "cosyvoice.py",
                 self.model / "cosyvoice3.yaml", self.reference)
        try:
            return (self.python.is_file() and os.access(self.python, os.X_OK)
                    and all(path.is_file() and os.access(path, os.R_OK) for path in files))
        except OSError:
            return False

    def device(self) -> str:
        if self.models is not None:
            return "gpu"
        free = self.free_vram()
        return "gpu" if free is not None and free >= GPU_FREE_MB else "cpu"

    def _start_worker(self, device: str) -> Any:
        argv = [str(self.python), "-I", "-B", "-X", "utf8", "-u",
                str(Path(__file__).with_name("cosyvoice_worker.py")),
                "--root", str(self.root), "--model", str(self.model), "--threads", "6"]
        if device == "cpu":
            argv.append("--cpu")
        return JsonWorker(lambda: argv, "CosyVoice3", load_sec=240.0, idle_sec=300.0,
                          log=self.log, error=CosyVoiceError)

    def stop(self) -> None:
        if self._worker is not None:
            self._worker.stop()
        self._worker = None
        self._worker_device = ""

    def speak(self, text: str, out: Path, sample: Path | None = None,
              prompt_text: str = "", tune: dict | None = None, mood: str = "") -> Path:
        if not self.available():
            raise CosyVoiceError("CosyVoice3 недоступен. Проверь права на запуск Python и чтение модели и образца голоса.")
        device = self.device()
        with heavy_job(self.home, "синтез CosyVoice3"):
            if device == "gpu" and self.models is not None:
                with VramLoan(self.models, lambda text: self.log.info("%s", text)):
                    try:
                        return self._synthesize(text, out, device, sample, prompt_text, tune, mood)
                    finally:

                        self.stop()
            return self._synthesize(text, out, device, sample, prompt_text, tune, mood)

    def revoice(self, source: Path, out: Path, sample: Path | None = None) -> Path:
        if not self.available():
            raise CosyVoiceError("CosyVoice3 недоступен. Проверь права на запуск Python и чтение модели и образца голоса.")
        device = self.device()
        with heavy_job(self.home, "Revoice CosyVoice3"):
            if device == "gpu" and self.models is not None:
                with VramLoan(self.models, lambda text: self.log.info("%s", text)):
                    try:
                        return self._revoice(source, out, device, sample)
                    finally:
                        self.stop()
            return self._revoice(source, out, device, sample)

    def _revoice(self, source: Path, out: Path, device: str, sample: Path | None) -> Path:
        reference = sample or self.reference
        if self._worker is None or self._worker_device != device:
            if self._worker is not None:
                self._worker.stop()
            self._worker = self._start_worker(device)
            self._worker_device = device
        out.parent.mkdir(parents=True, exist_ok=True)
        wav = out.with_suffix(".worker.wav")
        try:
            answer = self._worker.ask({"op": "revoice", "source": str(source),
                                       "sample": str(reference), "out": str(wav)}, timeout=1800.0)
            if out.suffix == ".wav":
                wav.replace(out)
                return out
            done = subprocess.run(
                ["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav), "-c:a",
                 "libopus", "-b:a", "64k", "-application", "audio", str(out)],
                capture_output=True, text=True, timeout=120)
            if done.returncode != 0 or not out.is_file():
                raise CosyVoiceError(f"ffmpeg не собрал Revoice: {done.stderr[:200]}")
        finally:
            wav.unlink(missing_ok=True)
        self.log.info("Revoice CosyVoice3: %.2f с речи на %s", answer.get("seconds", 0.0), device)
        return out

    def _synthesize(self, text: str, out: Path, device: str,
                    sample: Path | None, prompt_text: str,
                    tune: dict | None, mood: str) -> Path:
        reference = sample or self.reference
        prompt = prompt_text.strip() if sample is not None else self.prompt
        if not prompt:
            raise ValueError("для CosyVoice3 нужен точный текст образца")
        if self._worker is None or self._worker_device != device:
            if self._worker is not None:
                self._worker.stop()
            self._worker = self._start_worker(device)
            self._worker_device = device
        out.parent.mkdir(parents=True, exist_ok=True)
        wav = out.with_suffix(".worker.wav")
        try:
            answer = self._worker.ask({"op": "speak", "text": text, "sample": str(reference),
                                       "prompt_text": prompt, "out": str(wav),
                                       **delivery(tune, mood)}, timeout=1800.0)
            if out.suffix == ".wav":
                wav.replace(out)
                return out
            done = subprocess.run(
                ["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav), "-c:a",
                 "libopus", "-b:a", "64k", "-application", "audio", str(out)],
                capture_output=True, text=True, timeout=120)
            if done.returncode != 0 or not out.is_file():
                raise CosyVoiceError(f"ffmpeg не собрал голосовое: {done.stderr[:200]}")
        finally:
            wav.unlink(missing_ok=True)
        self.log.info("CosyVoice3: %.2f с речи на %s", answer.get("seconds", 0.0), device)
        return out
