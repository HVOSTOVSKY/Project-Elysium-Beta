"""On-demand multilingual transcription for local input files."""

import logging
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from ely.core.jsonworker import JsonWorker
from ely.core.jsonworker import WorkerError as STTError
from ely.kernel import Plugin, Risk, tool

CACHE: Path | None = None
WORKER = Path(__file__).with_name("worker.py")


class PartialTranscript(STTError):
    incomplete_transcript = True


class Speech(Plugin):
    def setup(self, ctx):
        sections = getattr(ctx.cfg, "raw_sections", None)
        self.opts = ctx.cfg.stt if sections is None else sections.get("stt", {})
        self.lang = getattr(ctx.cfg, "locale", "ru")
        self.engine = self.opts.get(
            "engine", "gigaam" if sections is None else "faster-whisper"
        )
        self.cache = (getattr(ctx, "home", None) or ctx.cfg.paths.home) / "speech"
        self.download = self.opts.get("download", sections is not None) is True
        self.model = None
        self.worker = None
        self.max_sec = int(self.opts.get("max_sec", 900))
        if not 1 <= self.max_sec <= 7200:
            raise ValueError("Invalid speech duration limit")
        self.python = Path(self.opts.get("python") or sys.executable).expanduser()
        if (
            self.engine not in ("faster-whisper", "whisper.cpp", "gigaam")
            or self.engine == "gigaam"
            and self.lang != "ru"
        ):
            raise ValueError("Unsupported speech profile")

        if self.engine == "gigaam":
            from .checkpoints import installed_checkpoint, resolve

            value = str(self.opts.get("model") or "")
            if getattr(ctx.cfg, "legacy_profile", False) is True:
                self.opts = self.opts.copy()
                if not self.opts.get("python"):
                    executable = "Scripts/python.exe" if os.name == "nt" else "bin/python"
                    python = ctx.cfg.paths.home / "venvs" / "stt" / executable
                    if python.is_file():
                        self.python = python
                        self.opts["python"] = str(python)
                if not value.endswith(".ckpt") and (existing := installed_checkpoint(value)):
                    value = str(existing)
            self.checkpoint = resolve(value, CACHE or self.cache / "gigaam")
            self.recognizer = self.checkpoint.argument
            self.weights_dir = self.checkpoint.path.parent
            if self.checkpoint.local:
                self.download = False
            threads = max(1, min(16, int(self.opts.get("threads", 4))))
            self.worker = JsonWorker(
                lambda: [
                    str(self.python),
                    "-B",
                    "-u",
                    str(WORKER),
                    *([] if self.opts.get("python") else ["--profile-deps"]),
                    "--model",
                    self.recognizer,
                    "--threads",
                    str(threads),
                    "--cache",
                    str(self.weights_dir),
                    "--scratch",
                    str(self.cache),
                    *([] if self.download else ["--offline"]),
                    "--limit",
                    str(self.max_sec),
                ],
                "GigaAM",
                load_sec=120,
                idle_sec=max(1, float(self.opts.get("idle_sec", 180))),
                log=logging.getLogger(__name__),
            )

    @property
    def _worker(self):
        return self.worker

    def missing(self):
        missing = self.checkpoint.missing()
        if missing is None:
            return ""
        if missing == self.checkpoint.path:
            return "GigaAM: не скачаны веса " + missing.name
        return "GigaAM: отсутствует токенизатор " + missing.name

    def weights(self):
        if self.engine == "gigaam":
            return not self.missing()
        if self.model is not None:
            return True
        model = self.opts.get("model") or ""
        if self.engine == "whisper.cpp":
            return bool(model and Path(model).expanduser().is_file())
        return self._offline_model() is not None

    def _offline_model(self):
        """Resolve the requested snapshot without fetching weights or a tokenizer."""
        model = self.opts.get("model") or "small"
        folder = Path(model).expanduser()
        if not folder.is_dir():
            try:
                from faster_whisper import download_model

                folder = Path(download_model(model, local_files_only=True, cache_dir=str(self.cache)))
            except (ImportError, OSError, ValueError):
                return None
        from .whisper_audio import missing_asset

        return None if missing_asset(folder) else folder

    def ready(self):
        import importlib.util
        import shutil

        if self.engine == "gigaam":
            return bool(
                shutil.which("ffmpeg")
                and self.python.is_file()
                and (
                    self.opts.get("python")
                    or importlib.util.find_spec("gigaam") is not None
                )
            )
        if self.engine == "whisper.cpp":
            return bool(shutil.which("whisper-cli") and shutil.which("ffmpeg") and self.weights())
        return (self.download or self.weights()) and importlib.util.find_spec("faster_whisper") is not None

    def health(self):
        if self.engine == "gigaam":
            if not self.ready():
                return (
                    False,
                    "GigaAM: проверьте FFmpeg и окружение Python (python -m venv)",
                )
            if issue := self.missing():
                return False, issue
        if self.engine == "faster-whisper" and not self.download and not self.weights():
            return False, "The selected offline Whisper model is missing."
        return self.ready(), self.engine

    def teardown(self):
        if self.worker:
            self.worker.stop()
        self.model = None

    @tool(
        "Transcribe a local audio file with the selected recognition engine.",
        risk=Risk.DANGER,
    )
    def transcribe_audio(self, path: str) -> str:
        return self.transcribe(path)

    def transcribe(self, path, timeout=1800):
        if self.engine == "gigaam":
            if not self.download and (issue := self.missing()):
                raise STTError(issue)
            if not self.ready():
                raise STTError(self.health()[1])
            source = Path(path).expanduser().absolute()
            answer = self.worker.ask({"path": str(source)}, timeout)
            if answer.get("incomplete"):
                raise PartialTranscript("Incomplete transcription")
            if not isinstance(answer.get("text"), str):
                raise STTError("Invalid GigaAM response")
            return answer["text"].strip()
        source = Path(path).expanduser().resolve(strict=True)
        if not source.is_file():
            raise ValueError("audio")
        from .whisper_audio import prepare

        model = self.opts.get("model") or "small"
        if self.engine == "faster-whisper" and self.model is None and not self.download:
            folder = self._offline_model()
            if folder is None:
                raise STTError("Missing offline Whisper model.bin, config.json or tokenizer.json")
            model = str(folder)
        self.cache.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=self.cache) as work:
            source = prepare(source, work, self.max_sec, self.engine, timeout)
            if self.engine == "whisper.cpp":
                model = Path(self.opts["model"]).expanduser().resolve(strict=True)
                output = Path(work) / "transcript"
                subprocess.run(
                    [
                        "whisper-cli",
                        "-m",
                        str(model),
                        "-l",
                        self.lang,
                        "-f",
                        str(source),
                        "-otxt",
                        "-of",
                        str(output),
                    ],
                    check=True,
                    timeout=timeout,
                    capture_output=True,
                )
                return output.with_suffix(".txt").read_text(encoding="utf8").strip()
            return self._recognize(source, model)

    def _recognize(self, source, model):
        if self.model is None:
            from faster_whisper import WhisperModel

            device = self.opts.get("device", "cpu")
            self.model = WhisperModel(
                str(Path(model).expanduser()) if model.startswith("~") else model,
                local_files_only=not self.download,
                device=device,
                compute_type="float16" if device == "cuda" else "int8",
                download_root=str(self.cache),
            )
        segments, _ = self.model.transcribe(
            str(source), language=self.lang, vad_filter=True
        )
        return "".join(segment.text for segment in segments).strip()


STTPlugin = Speech
