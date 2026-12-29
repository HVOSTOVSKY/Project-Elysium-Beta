"""Check and provision SheetSage2 for scores and covers."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from ely.paths import profile_home
from ely.studio.runtime import interpreter

from .ace import AceError


class CoverSetup:
    def __init__(self, home: Path | None = None) -> None:
        configured = os.environ.get("ELY_SHEETSAGE2")
        if configured:
            self.folder = Path(configured).expanduser()
        else:
            self.folder = (home or profile_home()) / "engines/sheetsage2"

    def ensure(self, transport) -> None:
        state = transport.call("GET", "/api/cover")
        if state.get("ready"):
            return
        self._install()
        transport.call("POST", "/api/cover/setup", {"folder": str(self.folder)}, timeout=300)

    def transcribe_cpu(self, audio: Path, out: Path, *, midi_only: bool = False) -> dict:
        audio = Path(audio)
        if not audio.is_file():
            raise AceError("Для CPU-транскрибации нужен исходный аудиофайл")
        configured = os.environ.get("ELY_ACEMUSIC_RUNNER")
        candidates = [Path(configured).expanduser()] if configured else sorted(
            (Path.home() / ".local/share/acemusic/runtime").glob(
                "*/venv/lib/python*/site-packages/acemusic/cover/sheetsage2_runner.py"),
            key=lambda path: path.stat().st_mtime_ns, reverse=True)
        if not candidates or not candidates[0].is_file():
            raise AceError("Не найден sheetsage2_runner.py установленного ACE")
        out.mkdir(parents=True, exist_ok=True)
        report = out / "ace-result.json"
        self._run([str(interpreter(self.folder / ".venv")), str(candidates[0]),
                   "--root", str(self.folder), "--audio", str(audio),
                   "--out", str(out), "--result", str(report)],
                  env=dict(os.environ, CUDA_VISIBLE_DEVICES=""))
        try:
            result = json.loads(report.read_text("utf-8"))
        except (OSError, ValueError) as error:
            raise AceError("SheetSage2 не вернул результат CPU-транскрибации") from error
        if not midi_only and (result.get("abc_error") or not result.get("abc")):
            raise AceError(f"SheetSage2 не собрал партитуру: {result.get('abc_error') or 'пустой ABC'}")
        midi = out / "transcription.mid"
        if midi.is_file():
            result["midi"] = str(midi)
        return result

    def _install(self) -> None:
        environment = self.folder / ".venv"
        python = interpreter(environment)
        marker = environment / ".elysium-ready"
        missing = []
        for repo, name in (("m-a-p/SheetSage2", "SheetSage2"),
                           ("m-a-p/MERT-v2-FullSong", "MERT-v2-FullSong")):
            target = self.folder / name
            if not target.is_dir() or not any(target.iterdir()):
                missing.append((repo, target))
        if not missing and python.is_file() and marker.is_file():
            return
        hf = shutil.which("hf")
        uv = shutil.which("uv")
        if (missing and not hf) or not uv:
            raise AceError("Для установки SheetSage2 требуется uv, для загрузки моделей нужен hf")
        marker.unlink(missing_ok=True)
        if hf:
            for repo, target in missing:
                self._run([hf, "download", repo, "--local-dir", str(target)])
        if not python.is_file():
            self._run([uv, "venv", "--python", "3.11", str(self.folder / ".venv")])
        self._run([uv, "pip", "install", "--python", str(python),
                       "-r", str(self.folder / "SheetSage2" / "requirements.txt")])
        marker.touch()

    @staticmethod
    def _run(args: list[str], env: dict | None = None) -> None:
        done = subprocess.run(args, capture_output=True, text=True, timeout=1800, env=env)
        if done.returncode:
            detail = (done.stderr or done.stdout).strip()
            raise AceError("Установка SheetSage2 не удалась: " + detail[-1200:])

def _check_midi(path: Path) -> None:
    import struct

    from .midi import read
    try:
        read(path)
    except (ValueError, OSError, struct.error, IndexError, ZeroDivisionError) as error:
        raise AceError(f"Не удалось прочитать MIDI с записи: {error}") from error

def audio_midi(folder: Path, ident: str, audio: Path, *, home: Path | None = None) -> Path:
    """Store the audible master's transcription separately from the ACE plan."""
    import tempfile
    if not audio.is_file():
        raise AceError("Не найден исходный аудиофайл")
    target = folder / f"{ident}-audio"
    result = target / "transcription.mid"
    if result.is_file():
        _check_midi(result)
        return result
    setup = CoverSetup(home)
    if not interpreter(setup.folder / ".venv").is_file():
        setup._install()
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        out = Path(tmp) / "sheet"
        setup.transcribe_cpu(audio, out, midi_only=True)
        midi = out / result.name
        _check_midi(midi)
        out.rename(target)
    return result

def recording_score(folder: Path, ident: str, master: Path, *, home: Path | None = None) -> dict:
    """Reuse analysis of the rendered master, excluding the model's draft score."""
    report = folder / f"{ident}-audio" / "ace-result.json"
    if not report.is_file():
        audio_midi(folder, ident, master, home=home)
    try:
        result = json.loads(report.read_text("utf-8"))
    except (OSError, ValueError) as error:
        raise AceError("Не удалось прочитать разбор записи") from error
    if not result.get("abc") or result.get("abc_error"):
        raise AceError("Не удалось снять партитуру с записи. Попробуй кавер по нотам.")
    return result
