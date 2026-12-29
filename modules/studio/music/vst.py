"""Discover VST3 plug-ins and invoke the studio host in vst_host.py."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import threading
import wave
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING

from ely.studio.runtime import interpreter

if TYPE_CHECKING:
    from .faust import Instruments

HOST = Path(__file__).with_name("vst_host.py")

def _complete(path: Path) -> bool:
    try:
        with wave.open(str(path), "rb") as reader:
            frames = reader.getnframes()
            if (not frames or reader.getnchannels() != 2 or reader.getsampwidth() != 2
                    or reader.getframerate() != 44100):
                return False
            reader.setpos(frames - 1)
            return len(reader.readframes(1)) == 4
    except (OSError, EOFError, wave.Error):
        return False

def cached_render(rack: VstRack, out: Path, task: Callable[[], dict]) -> Path:
    if _complete(out):
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".render-") as tmp:
        pending = Path(tmp) / "render.wav"
        rack.call({**task(), "out": str(pending)})
        if not _complete(pending):
            raise ValueError("VST-хост не вернул полный стереофайл WAV")
        pending.replace(out)
    return out

def _host_env() -> dict[str, str]:
    return {**os.environ, "PYTHONIOENCODING": "utf-8"}

def _wait_editor(proc: subprocess.Popen) -> None:
    code = proc.wait()
    if code:
        logging.getLogger(__name__).warning("Редактор VST завершился с кодом %s", code)

def _system_roots() -> list[Path]:
    """Use the platform folders in the desktop DAW browser, in the same order."""
    if sys.platform == "win32":
        roots = []
        for key, suffix in (("CommonProgramFiles", "VST3"), ("LOCALAPPDATA", "Programs/Common/VST3")):
            folder = os.environ.get(key)
            if folder and Path(folder).is_absolute():
                roots.append(Path(folder) / suffix)
        return roots
    if sys.platform == "darwin":
        return [Path.home() / "Library/Audio/Plug-Ins/VST3", Path("/Library/Audio/Plug-Ins/VST3")]
    return [Path.home() / ".vst3", Path("/usr/lib/vst3"), Path("/usr/local/lib/vst3")]

def _bundles(root: Path) -> Iterator[Path]:
    """Treat a VST3 directory as one instrument, including on case-sensitive volumes."""
    if not root.is_dir():
        return
    for directory, folders, files in os.walk(root):
        for name in folders + files:
            if name.startswith(".") or not name.lower().endswith(".vst3"):
                continue
            path = Path(directory) / name
            if path.is_file() or path.is_dir():
                yield path
        folders[:] = [name for name in folders
                      if not name.startswith(".") and not name.lower().endswith(".vst3")]

class VstRack:
    def __init__(self, home: Path):
        self.home = Path(home)
        self.ely: Instruments | None = None
        self.python = interpreter(self.home / "venvs" / "daw")
        self.states = self.home / "music" / "vst-states"
        self.cache = self.home / "music" / "cache" / "vst"
        self.roots = [self.home / "music" / "vst", *_system_roots()]

        extra = self.home / "music" / "vst-folders.json"
        try:
            listed = json.loads(extra.read_text("utf-8"))
        except (OSError, ValueError):
            listed = []
        if isinstance(listed, list):
            self.roots.extend(Path(x) for x in listed if isinstance(x, str) and x)

    def ready(self) -> bool:
        return self.python.is_file() and os.access(self.python, os.X_OK)

    def plugins(self) -> dict[str, Path]:
        found: dict[str, Path] = {}
        for root in dict.fromkeys(self.roots):
            for path in sorted(_bundles(root)):
                found.setdefault(path.stem, path)
        return found

    def find(self, name: str) -> tuple[str, Path]:
        plugins = self.plugins()
        low = (name or "").strip().lower()
        for key, path in plugins.items():
            if key.lower() == low:
                return key, path
        for key, path in plugins.items():
            if low and low in key.lower():
                return key, path
        raise ValueError(f"нет VST «{name}»; есть: {', '.join(plugins) or 'ничего'}")

    def state_path(self, piece_id: str, track: str) -> Path:
        safe = re.sub(r"[^\w-]+", "_", track)[:40]
        return self.states / f"{piece_id}__{safe}.state"

    def call(self, task: dict, timeout: float = 300) -> dict:
        if not self.ready():
            raise ValueError("VST-хост не поставлен: нет $ELY_HOME/venvs/daw")
        done = subprocess.run([str(self.python), str(HOST)], input=json.dumps(task).encode("utf-8"),
                              capture_output=True, env=_host_env(), timeout=timeout)
        diagnostic = done.stderr.decode("utf-8", "replace").strip()[-300:]
        if done.returncode:
            raise ValueError(f"VST-хост завершился с кодом {done.returncode}: {diagnostic}")
        line = next((x for x in reversed(done.stdout.split(b"\n")) if x.startswith(b"{")), b"")
        if not line:
            raise ValueError(f"VST-хост молчит: {diagnostic}")
        got = json.loads(line.decode("utf-8"))
        if not isinstance(got, dict):
            raise ValueError("Некорректный ответ VST-хоста")
        if got.get("ok") is not True:
            raise ValueError(f"VST: {got.get('error')}")
        return got

    def render(self, piece, track, seconds_of) -> Path:
        """Render plug-in notes to WAV and cache by notes, parameters and plug-in state."""
        info = track.vst or {}
        _name, path = self.find(info.get("plugin", ""))
        state = self.state_path(piece.id, track.name)
        notes = [[n.pitch, n.vel, round(seconds_of(n.start), 4), round(seconds_of(n.dur), 4)]
                 for n in track.sorted()]
        seconds = max((s + d for _p, _v, s, d in notes), default=1.0) + 3.0
        try:
            stat = state.stat()
        except FileNotFoundError:
            stamp = None
        else:
            stamp = (str(state), stat.st_mtime_ns, stat.st_size, stat.st_ino)
        key = hashlib.sha1(json.dumps([str(path), notes, info.get("params"), stamp],
                                      sort_keys=True).encode()).hexdigest()[:20]
        out = self.cache / f"{key}.wav"
        return cached_render(self, out, lambda: {
            "op": "render", "plugin": str(path), "state": str(state),
            "params": info.get("params") or {}, "notes": notes, "seconds": seconds,
        })

    def params(self, piece, track, query: str = "", limit: int = 60) -> dict:
        _name, path = self.find((track.vst or {}).get("plugin", ""))
        return self.call({"op": "params", "plugin": str(path), "query": query, "limit": limit,
                          "state": str(self.state_path(piece.id, track.name))})

    def set(self, piece, track, params: dict) -> dict:
        _name, path = self.find((track.vst or {}).get("plugin", ""))
        state = self.state_path(piece.id, track.name)
        state.parent.mkdir(parents=True, exist_ok=True)
        return self.call({"op": "set", "plugin": str(path), "state": str(state),
                          "params": params, "save": str(state)})

    def editor(self, piece, track) -> None:
        """Open the plug-in editor in the background and capture state when it closes."""
        _name, path = self.find((track.vst or {}).get("plugin", ""))
        state = self.state_path(piece.id, track.name)
        state.parent.mkdir(parents=True, exist_ok=True)
        task = json.dumps({"op": "editor", "plugin": str(path), "state": str(state),
                           "save": str(state)})
        proc = subprocess.Popen([str(self.python), str(HOST)], stdin=subprocess.PIPE,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                encoding="utf-8", env=_host_env(), start_new_session=True)
        try:
            if proc.stdin is None:
                raise RuntimeError("Не удалось передать настройки редактору VST")
            with proc.stdin as stream:
                stream.write(task)
            threading.Thread(target=_wait_editor, args=(proc,), name="vst-editor", daemon=True).start()
        except BaseException:
            proc.kill()
            proc.wait()
            raise
