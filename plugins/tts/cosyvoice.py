"""CosyVoice3 synthesis for replies and studio recordings."""
from __future__ import annotations

import os
import subprocess
from collections.abc import Callable
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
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

def _readable(path: Path) -> bool:
    try:
        return path.is_file() and os.access(path, os.R_OK)
    except OSError:
        return False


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
                    and all(_readable(path) for path in files))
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

    def _check_files(self, sample: Path | None, source: Path | None = None) -> None:
        if not self.available():
            raise CosyVoiceError("CosyVoice3 недоступен. Проверь права на запуск Python и чтение модели и образца голоса.")
        for path, label in ((sample, "образец голоса"), (source, "исходную запись")):
            if path is not None and not _readable(path):
                raise CosyVoiceError(f"CosyVoice3 не может прочитать {label}.")

    def speak(self, text: str, out: Path, sample: Path | None = None,
              prompt_text: str = "", tune: dict | None = None, mood: str = "") -> Path:
        prompt = prompt_text.strip() if sample is not None else self.prompt
        if not prompt or not prompt.strip():
            raise ValueError("для CosyVoice3 нужен точный текст образца")
        self._check_files(sample)
        # Reject the same invalid requests as the worker before releasing the chat model.
        if not 0 < len(text.strip()) <= 20_000:
            raise CosyVoiceError("пустой или слишком длинный текст")
        return self._record(out, {"op": "speak", "text": text, "sample": str(sample or self.reference),
                                  "prompt_text": prompt, **delivery(tune, mood)})

    def revoice(self, source: Path, out: Path, sample: Path | None = None) -> Path:
        self._check_files(sample, source)
        return self._record(out, {"op": "revoice", "source": str(source),
                                  "sample": str(sample or self.reference)})

    def _record(self, out: Path, payload: dict[str, Any]) -> Path:
        device = self.device()
        label = "Revoice" if payload["op"] == "revoice" else "синтез"
        out.parent.mkdir(parents=True, exist_ok=True)
        # Stage both formats on the destination filesystem. Only replace a finished take.
        with heavy_job(self.home, f"{label} CosyVoice3"), TemporaryDirectory(dir=out.parent) as folder:
            wav = Path(folder) / "voice.wav"
            with ExitStack() as resources:
                if device == "gpu" and self.models is not None:
                    resources.enter_context(VramLoan(self.models, lambda text: self.log.info("%s", text)))
                    resources.callback(self.stop)
                if self._worker is None or self._worker_device != device:
                    self.stop()
                    self._worker = self._start_worker(device)
                    self._worker_device = device
                answer = self._worker.ask({**payload, "out": str(wav)}, timeout=1800.0)
                if not wav.is_file() or not wav.stat().st_size:
                    raise CosyVoiceError("CosyVoice3 не вернул запись.")
                ready = wav
                if out.suffix.lower() != ".wav":
                    ready = Path(folder) / ("encoded" + out.suffix)
                    done = subprocess.run(
                        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav), "-c:a",
                         "libopus", "-b:a", "64k", "-application", "audio", str(ready)],
                        capture_output=True, text=True, timeout=120)
                    if done.returncode != 0 or not ready.is_file() or not ready.stat().st_size:
                        raise CosyVoiceError(f"ffmpeg не собрал запись ({label}): {done.stderr[:200]}")
                    self.log.info("%s CosyVoice3: %.2f с речи на %s", label, answer.get("seconds", 0.0), device)
            ready.replace(out)
        return out
