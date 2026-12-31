'Elysium'
from __future__ import annotations

import ast
import base64
import json
import os
import struct
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

PORT = 1922
IDLE_SEC = 600.0
START_SEC = 90.0
THREADS = 6
NEEDED = ("build/zonos3-server" + (".exe" if os.name == "nt" else ""), "gguf/backbone-ptq.gguf", "gguf/zac-keep2.gguf",
          "gguf/spk-encoder.gguf", "gguf/steer.gguf")

class ZonosError(RuntimeError):
    """Report a ZONOS failure so the caller can fall back to the previous voice."""

class ZonosEngine:
    """Start ZONOS3 on demand and stop it after an idle period."""

    def __init__(self, root: Path, voices_dir: Path, log: Any,
                 port: int = PORT, idle_sec: float = IDLE_SEC) -> None:
        self.root = Path(root).absolute()
        self.voices_dir = voices_dir
        self.log = log
        self.url = f"http://127.0.0.1:{port}"

        self.decoder = "full_mr"
        self.speaker = "reference"

        self.base_controls: dict[str, float] = {"delivery.conversational": 2.5,
                                                "expressive.expressive": 3.0}
        self.sampling: dict[str, float] = {"temperature": 0.9, "top_p": 0.85}
        self.port = port
        self.idle_sec = idle_sec
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._used = 0.0
        self._timer: threading.Timer | None = None
        self._sample_session: tuple[Path, str, str] | None = None

    def available(self) -> bool:
        server, *weights = (self.root / name for name in NEEDED)
        try:
            return (server.is_file() and os.access(server, os.X_OK)
                    and all(path.is_file() and os.access(path, os.R_OK) for path in weights))
        except OSError:
            return False

    def _reference_name(self, name: str) -> str:

        folder = self.voices_dir / "zonos"
        if name == "eliza" and all((folder / f"eliza-studio.{part}.npy").is_file()
                                   for part in ("embedding", "codes")):
            return "eliza-studio"
        return name

    def voice_file(self, name: str) -> Path | None:
        path = self.voices_dir / "zonos" / f"{self._reference_name(name)}.embedding.npy"
        return path if name and path.is_file() else None

    def codes_for(self, name: str) -> list[list[int]] | None:

        path = self.voices_dir / "zonos" / f"{self._reference_name(name)}.codes.npy"
        if not name or not path.is_file():
            return None
        return read_codes(path.read_bytes())

    def alive(self) -> bool:
        return self._ping()

    def _ping(self) -> bool:
        try:
            with urllib.request.urlopen(f"{self.url}/v2/capabilities", timeout=2) as r:
                return r.status == 200
        except (OSError, urllib.error.URLError):
            return False

    def _ensure(self) -> None:
        if self._ping():
            return
        if not self.available():
            raise ZonosError("ZONOS3 недоступен. Проверь права на запуск сервера и чтение моделей.")
        if self._proc is not None and self._proc.poll() is None:
            self._proc.terminate()
        log_path = self.root / "elysium-server.log"
        env = dict(os.environ, OMP_NUM_THREADS=str(THREADS))
        with log_path.open("ab") as sink:

            self._proc = subprocess.Popen(
                [str(self.root / NEEDED[0]), str(self.root / "gguf" / "backbone-ptq.gguf"),
                 "--cpu", "--host", "127.0.0.1", "--port", str(self.port), "--batch", "1",
                 "--tts-default-voices-dir", ""],
                cwd=str(self.root), stdout=sink, stderr=subprocess.STDOUT, env=env)
        began = time.time()
        while time.time() - began < START_SEC:
            if self._proc.poll() is not None:
                raise ZonosError(f"сервер ZONOS3 упал при старте (код {self._proc.returncode}), "
                                 f"лог: {log_path}")
            if self._ping():
                self.log.info("ZONOS3 поднят за %.0f с", time.time() - began)
                return
            time.sleep(0.5)
        self.stop()
        raise ZonosError(f"сервер ZONOS3 не ответил за {START_SEC:.0f} с")

    def _arm_idle(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
        self._timer = threading.Timer(self.idle_sec, self._idle)
        self._timer.daemon = True
        self._timer.start()

    def _idle(self) -> None:
        with self._lock:
            if time.time() - self._used >= self.idle_sec - 1:
                self.stop()

    def stop(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        proc, self._proc = self._proc, None
        self._sample_session = None
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()

    def end_sample(self, sample: Path) -> None:
        """Release an orphaned reference session after a studio job fails."""
        with self._lock:
            if self._sample_session is not None and self._sample_session[0] == sample:
                self.stop()

    def say(self, parts: list[tuple[str, dict[str, float]]], voice: str, wav: Path,
            timeout: float = 300.0, sample: Path | None = None,
            tune: dict[str, float] | None = None, sample_last: bool = True) -> None:

        session = ""
        speaker: dict[str, Any] = {}
        if sample is None:
            emb_path = self.voice_file(voice)
            if emb_path is None:
                raise ZonosError(f"нет отпечатка голоса «{voice}»")
            codes = self.codes_for(voice) if self.speaker == "reference" else None
            if codes is not None:
                speaker = {"speaker_reference_codes": codes, "speaker_mode": "reference"}
            else:
                speaker = {"speaker_embedding_base64": base64.b64encode(emb_path.read_bytes()).decode(),
                           "speaker_mode": "embedding"}
        base = tune_controls(self.base_controls, tune)
        pieces: list[Path] = []
        try:
            with self._lock:
                complete = False
                try:
                    if sample is not None and self._sample_session is not None \
                            and self._sample_session[0] != sample:
                        self.stop()
                    previous = self._proc
                    self._ensure()
                    if sample is not None and (self._proc is None or self._proc.poll() is not None):
                        raise ZonosError("сервер ZONOS3 запущен вне Элизиума: разовый образец "
                                         "нельзя удалить из его памяти после озвучки")
                    if self._proc is not previous:
                        self._sample_session = None
                    if sample is not None:
                        if self._sample_session is None:
                            session = f"elysium-{os.getpid()}-{time.time_ns():x}"
                            speaker_id = self._upload(sample, session, timeout)
                            self._sample_session = (sample, session, speaker_id)
                        else:
                            _path, session, speaker_id = self._sample_session
                        speaker = {"speaker_embedding_id": speaker_id, "speaker_mode": "reference"}
                    for n, (text, controls) in enumerate(parts):
                        piece = wav.with_name(f"{wav.stem}-z{n}.wav")
                        piece.write_bytes(self._generate(text, controls, speaker, timeout, base, session))
                        pieces.append(piece)
                    _join(pieces, wav)
                    self._used = time.time()
                    complete = True
                    if sample is None or not sample_last:
                        self._arm_idle()
                finally:

                    if sample is not None and (sample_last or not complete):
                        self.stop()
        finally:
            for piece in pieces:
                piece.unlink(missing_ok=True)

    def _upload(self, sample: Path, session: str, timeout: float) -> str:
        """Upload one sample and reuse the resulting voice codes across fragments."""
        body = {"speaker_audio_base64": base64.b64encode(sample.read_bytes()).decode(),
                "speaker_audio_name": sample.name, "label": "образец"}
        ask = urllib.request.Request(f"{self.url}/v2/speakers", json.dumps(body).encode(),
                                     {"Content-Type": "application/json", "X-TTS-Session-ID": session})
        try:
            with urllib.request.urlopen(ask, timeout=timeout) as r:
                got = json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as error:
            raise ZonosError(f"образец не принят ({error.code}): {error.read()[:200]!r}") from None
        except (OSError, urllib.error.URLError, ValueError) as error:
            raise ZonosError(f"образец не принят: {error}") from None
        spk = str(got.get("id") or "") if isinstance(got, dict) else ""
        if not spk:
            raise ZonosError("сервер не вернул id образца")
        return spk

    def _generate(self, text: str, controls: dict[str, float], speaker: dict[str, Any],
                  timeout: float, base: dict[str, float] | None = None,
                  session: str = "") -> bytes:
        body: dict[str, Any] = {"text": text, "stream": False, "format": "wav", "seed": 1,
                                "controls": merge_controls(self.base_controls if base is None else base,
                                                           controls),
                                **self.sampling, **speaker}
        if self.decoder:
            body["decoder"] = self.decoder
        headers = {"Content-Type": "application/json"}
        if session:
            headers["X-TTS-Session-ID"] = session
        ask = urllib.request.Request(f"{self.url}/v2/generate", json.dumps(body).encode(), headers)
        try:
            with urllib.request.urlopen(ask, timeout=timeout) as r:
                data = r.read()
        except urllib.error.HTTPError as error:
            raise ZonosError(f"ZONOS3 {error.code}: {error.read()[:200]!r}") from None
        except (OSError, urllib.error.URLError) as error:
            raise ZonosError(f"ZONOS3 не ответил: {error}") from None
        if not data.startswith(b"RIFF"):
            raise ZonosError("ZONOS3 вернул не WAV")
        return data

TUNE = {"tempo": ("delivery.tempo", -2.0, 2.0),
        "expressive": ("expressive.expressive", 0.0, 5.0)}

_ADDITIVE = frozenset({"delivery.tempo"})

def tune_controls(base: dict[str, float], tune: dict[str, float] | None) -> dict[str, float]:
    """Override individual delivery settings while retaining other base controls."""
    out = dict(base)
    for key, value in (tune or {}).items():
        if key in TUNE:
            name, low, high = TUNE[key]
            out[name] = max(low, min(high, float(value)))
    return out

def merge_controls(base: dict[str, float], mood: dict[str, float]) -> dict[str, float]:
    out = dict(base)
    for name, value in mood.items():
        out[name] = round(out.get(name, 0.0) + value, 3) if name in _ADDITIVE else value
    return out

def read_codes(data: bytes) -> list[list[int]] | None:

    if not data.startswith(b"\x93NUMPY") or len(data) < 10:
        return None
    size = struct.unpack("<H", data[8:10])[0]
    try:
        head = ast.literal_eval(data[10:10 + size].decode("latin-1").strip())
    except (ValueError, SyntaxError):
        return None
    shape = head.get("shape") if isinstance(head, dict) else None
    if head.get("descr") != "<i4" or head.get("fortran_order") or not shape \
            or len(shape) != 2 or shape[1] != 10:
        return None
    rows, cols = shape
    flat = struct.unpack(f"<{rows * cols}i", data[10 + size:10 + size + 4 * rows * cols])
    return [list(flat[r * cols:(r + 1) * cols]) for r in range(rows)]

def _join(pieces: list[Path], wav: Path) -> None:
    """Join WAV fragments with a short pause between segments."""
    if len(pieces) == 1:
        pieces[0].replace(wav)
        return
    inputs: list[str] = []
    for p in pieces:
        inputs += ["-i", str(p)]
    pads = "".join(f"[{n}:a]apad=pad_dur=0.22[a{n}];" for n in range(len(pieces) - 1))
    chain = "".join(f"[a{n}]" for n in range(len(pieces) - 1)) + f"[{len(pieces) - 1}:a]"
    done = subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex",
         f"{pads}{chain}concat=n={len(pieces)}:v=0:a=1[out]", "-map", "[out]", str(wav)],
        capture_output=True, text=True, timeout=120)
    if done.returncode != 0 or not wav.is_file():
        raise ZonosError(f"склейка: {done.stderr[:200]}")
