"""Separate mastered audio into stems with Demucs v4."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from ely.paths import profile_home

NAMES = ("vocals", "drums", "bass", "other")

class StemSeparator:
    def __init__(self, home: Path, log: Any, binary: Path | None = None) -> None:
        self.home = Path(home)
        self.log = log
        found = shutil.which("demucs")
        self.binary = binary or Path(os.environ.get(
            "ELY_DEMUCS", found or profile_home() / "engines" / "demucs" / "bin" / "demucs"))

    def available(self) -> bool:
        return self.binary.is_file() and os.access(self.binary, os.X_OK)

    def separate(self, ident: str, master: Path) -> list[dict]:
        if not self.available():
            raise ValueError("Demucs не установлен: нет исполняемого demucs")
        master = Path(master)
        if not master.is_file():
            raise ValueError("сначала нужен готовый FLAC-мастер")
        root = self.home / "music" / "generations" / "stems"
        root.mkdir(parents=True, exist_ok=True)
        env = dict(os.environ, PYTORCH_NO_CUDA_MEMORY_CACHING="1")
        if not re.fullmatch(r"ace[0-9a-f]{20}", ident):
            raise ValueError("неверный идентификатор трека")

        folder = root / "float" / ident
        folder.parent.mkdir(exist_ok=True)
        rows = [{"name": name, "path": str(folder / f"{name}.wav"),
                 "url": f"/music/stems/float/{ident}/{name}.wav"} for name in NAMES]
        if all(Path(row["path"]).is_file() for row in rows):
            return rows
        with tempfile.TemporaryDirectory(dir=root) as temp:
            done = subprocess.run(
                [str(self.binary), "-n", "htdemucs", "--segment", "7", "--float32",
                 "--clip-mode", "none", "--overlap", "0.5", "--shifts", "2",
                 "-o", temp, str(master)],
                capture_output=True, text=True, timeout=3600, env=env)
            output = Path(temp) / "htdemucs" / master.stem
            if done.returncode or any(not (output / f"{name}.wav").is_file() for name in NAMES):
                detail = (done.stderr or done.stdout).strip()
                raise RuntimeError("Demucs не разложил трек: " + (detail[-1200:] or "файлы не появились"))
            if folder.exists():
                folder.rename(folder.with_name(f"{ident}-incomplete-{os.urandom(4).hex()}"))
            output.rename(folder)
        return rows
