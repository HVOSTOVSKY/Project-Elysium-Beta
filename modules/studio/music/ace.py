"""Generate songs locally with ACE-Music Flash and manage GPU memory."""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from ely.core.creative import creative
from ely.core.heavy import heavy_job
from ely.core.music_root import music_path
from ely.core.vram import VramLoan

API = "http://127.0.0.1:23765"

class AceError(RuntimeError):
    pass

class AceTransport:
    def __init__(self, base_url: str = API) -> None:
        self.base_url = base_url.rstrip("/")

    def call(self, method: str, path: str, body: dict | None = None, raw: bool = False,
             timeout: float = 180):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        request = urllib.request.Request(
            self.base_url + path, data=data, method=method,
            headers={"Content-Type": "application/json; charset=utf-8"})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as reply:
                payload = reply.read()
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", "replace")[:800]
            raise AceError(f"ACE HTTP {error.code}: {detail}") from error
        except OSError as error:
            raise AceError(f"ACE недоступен: {error}") from error
        return payload if raw else json.loads(payload.decode("utf-8"))

    def upload(self, path: Path, workspace: str) -> dict:
        request = urllib.request.Request(
            self.base_url + "/api/library/upload", data=path.read_bytes(), method="POST",
            headers={"Content-Type": "application/octet-stream",
                     "X-Filename": urllib.parse.quote(path.name),
                     "X-Workspace": urllib.parse.quote(workspace)})
        try:
            with urllib.request.urlopen(request, timeout=180) as reply:
                return json.loads(reply.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", "replace")[:800]
            raise AceError(f"ACE upload HTTP {error.code}: {detail}") from error
        except OSError as error:
            raise AceError(f"ACE недоступен: {error}") from error

class AceService:
    def __init__(self, home: Path, log: Any, binary: Path | None = None) -> None:
        found = shutil.which("acemusic")
        self.binary = (binary or (Path(found) if found else Path.home() / ".local/bin/acemusic")).expanduser()
        self.out = home / "music" / "ace-library"
        self.log = log

    def available(self) -> bool:
        return self.binary.is_file() and os.access(self.binary, os.X_OK)

    def start(self) -> None:
        if not self.available():
            raise AceError(f"ACE-Music не установлен или недоступен: {self.binary}")
        self.out.mkdir(parents=True, exist_ok=True)
        done = subprocess.run(
            [str(self.binary), "service", "start", "--staged", "--loop-depth", "3",
             "--kv-cache-memory-bytes", "700000000", "--out", str(self.out)],
            capture_output=True, encoding="utf-8", errors="replace", timeout=1800)
        if done.returncode:
            raise AceError((done.stderr or done.stdout).strip()[-1200:] or "служба не поднялась")

    def stop(self) -> None:
        if not self.available():
            return
        try:
            done = subprocess.run([str(self.binary), "service", "stop"],
                                  capture_output=True, encoding="utf-8", errors="replace", timeout=90)
        except (OSError, subprocess.SubprocessError) as error:
            # Cleanup must not replace a saved result or hide the generation error.
            self.log.warning("ACE не остановился: %s", error)
            return
        if done.returncode:
            self.log.warning("ACE не остановился: %s", (done.stderr or done.stdout).strip()[-500:])

class AceGenerator:
    def __init__(self, home: Path, log: Any, *, models: Any = None,
                 service: Any = None, transport: Any = None, stemmer: Any = None,
                 pause: float = 1.0) -> None:
        self.home = Path(home)
        self.folder = self.home / "music" / "generations"
        self.log = log
        self.models = models
        self.service = service or AceService(self.home, log)
        self.transport = transport or AceTransport()
        if stemmer is None:
            from .stems import StemSeparator
            stemmer = StemSeparator(self.home, log)
        self.stemmer = stemmer
        self.pause = pause
        self.lock = threading.RLock()
        self.jobs: dict[str, dict] = {}
        self._closed = threading.Event()
        self._pending: dict[str, str] = {}

    def close(self) -> None:
        with self.lock:
            self._closed.set()
            pending = list(self._pending.items())
        for ident, scope in pending:
            try:
                creative.cancel(ident, {scope})
            except OSError as exc:
                self.log.warning("ACE · %s: %s", ident, exc)

    def _require_open(self) -> None:
        if self._closed.is_set():
            raise ValueError("Студия ACE закрыта")

    def _check_cancelled(self, ident: str) -> None:
        with self.lock:
            if self._closed.is_set():
                self._update(ident, cancelled=True)
            if self.jobs[ident].get("cancelled"):
                raise AceError("остановлено")

    def available(self) -> bool:
        return bool(self.service.available())

    @staticmethod
    def request(data: dict) -> dict:
        caption = str(data.get("caption") or "").strip()
        if not caption:
            raise ValueError("нужно описание музыки")
        lyrics = str(data.get("lyrics") or "").strip()
        if len(caption) + len(lyrics) > 4096:
            raise ValueError("описание и текст песни вместе не должны превышать 4096 символов")
        request: dict[str, Any] = {"caption": caption, "lyrics": lyrics, "workspace": "elysium"}
        if data.get("duration") is not None and str(data["duration"]).strip().lower() not in {"", "auto", "авто"}:
            duration = int(data["duration"])
            if not 1 <= duration <= 600:
                raise ValueError("длительность — от 1 до 600 секунд")
            request["duration"] = duration
        if data.get("seed") not in (None, ""):
            request["seed"] = int(data["seed"])
        if data.get("bpm") not in (None, ""):
            bpm = float(data["bpm"])
            if not 20 <= bpm <= 300:
                raise ValueError("темп — от 20 до 300 BPM")
            request["bpm"] = bpm
        if data.get("keyscale"):
            request["keyscale"] = str(data["keyscale"]).strip()[:40]
        if data.get("timesignature") not in (None, ""):
            meter = int(data["timesignature"])
            if not 1 <= meter <= 16:
                raise ValueError("размер — от 1 до 16 долей в такте")
            request["timesignature"] = meter
        score = str(data.get("score") or "").strip()
        if len(score) > 24000:
            raise ValueError("ABC-партитура не должна превышать 24000 символов")
        if score:
            request["score"] = score
        request["abc"] = bool(data.get("abc") or score)
        if not request["abc"] and data.get("music") is False:
            raise ValueError("режим только партитуры требует ABC или готовый score")
        if data.get("music") is False:
            request["music"] = False
        if data.get("sampler"):
            sampler = str(data["sampler"])
            if sampler not in {"midpoint", "ab3", "euler16"}:
                raise ValueError("sampler: midpoint, ab3 или euler16")
            request["sampler"] = sampler
        if data.get("steps") not in (None, ""):
            steps = int(data["steps"])
            if not 1 <= steps <= 100:
                raise ValueError("steps: от 1 до 100")
            request["steps"] = steps
        if data.get("redo") not in (None, ""):
            redo = int(data["redo"])
            if redo not in {12, 16, 32}:
                raise ValueError("redo: 12, 16 или 32")
            request["redo"] = redo
        if data.get("cfg_scale") not in (None, ""):
            guidance = float(data["cfg_scale"])
            if guidance != 1.0:
                raise ValueError("Для ACE-Music Flash оставь CFG scale пустым или укажи 1")
            request["cfg_scale"] = guidance
        if not lyrics:
            request.pop("lyrics")
        return request

    def _enqueue(self, ident, run, kind):
        scope = self.get(ident).get("scope", "")

        def cancel():
            with self.lock:
                self._pending.pop(ident, None)
            if kind == "music":
                self._update(ident, status="stopped", cancelled=True)
                self._save(ident)
            elif kind == "upload":
                self._update(ident, status="stopped")
            else:
                self._update(ident, **{"stem_status" if kind == "stems" else "midi_status": ""})

        def dispatch():
            with self.lock:
                self._pending.pop(ident, None)
                if self._closed.is_set():
                    cancel()
                    return
            run()

        with self.lock:
            try:
                self._require_open()
                self._pending[ident] = scope
                creative.submit(ident, kind, scope, dispatch, cancel)
            except (ValueError, RuntimeError):
                cancel()
                raise

    def start(self, data: dict, *, background: bool = True,
              retake: dict | None = None, cover: dict | None = None, scope: str = "") -> dict:
        request = self.request(data)
        ident = "ace" + uuid.uuid4().hex[:20]
        now = time.time()
        job = {"id": ident, "status": "queued", "caption": request["caption"],
               "lyrics": request.get("lyrics", ""), "created": now, "updated": now,
               "seconds": 0.0, "file": "", "url": "", "master_url": "",
               "midi": "", "midi_url": "", "score": request.get("score", ""), "stems": [],
               "stem_status": "", "error": ""}
        for key in ("duration", "seed", "bpm", "abc", "music", "keyscale",
                    "timesignature", "steps", "cfg_scale", "redo", "sampler"):
            if key in request:
                job[key] = request[key]
        if scope:
            job["scope"] = scope
        if retake:
            job.update(source=retake["source"], retake_seconds=retake["seconds"])
        if cover:
            job["source"] = cover["source"]
        with self.lock:
            self._require_open()
            self.jobs[ident] = job
        if background:
            self._enqueue(ident, lambda: self._run(ident, request, retake, cover), "music")
        else:
            self._run(ident, request, retake, cover)
        return self.get(ident)

    def retake(self, ident: str, seconds: float, seed: int | str = "", *,
               background: bool = True) -> dict:
        source = self.get(ident)
        session = str(source.get("session") or "")
        if not session or source.get("status") not in {"complete", "stopped", "paused"}:
            raise ValueError("retake доступен для завершённой, paused или stopped песни")
        seconds = float(seconds)
        if not 0.08 <= seconds <= float(source.get("seconds") or 0):
            raise ValueError("точка retake должна лежать внутри исходного трека")
        data = {key: source[key] for key in (
            "caption", "lyrics", "duration", "seed", "bpm", "abc", "music",
            "keyscale", "timesignature", "steps", "cfg_scale", "redo", "sampler")
            if source.get(key) not in (None, "")}
        data["seed"] = seed
        fork = {"source": ident, "session": session, "seconds": seconds}
        if seed not in (None, ""):
            fork["seed"] = int(seed)
        return self.start(data, background=background, retake=fork, scope=source.get("scope", ""))

    def cover(self, ident: str, caption: str, seed: int | str = "", *,
              background: bool = True, options: dict | None = None) -> dict:
        source = self.get(ident)
        session = str(source.get("session") or "")
        if not session or source.get("status") != "complete":
            raise ValueError("кавер доступен после загрузки или генерации исходника")
        options = options or {}
        data = {}
        for key in ("lyrics", "bpm", "keyscale", "timesignature", "steps",
                    "redo", "sampler", "cfg_scale"):

            value = options.get(key, source.get(key))
            if key in ("bpm", "keyscale", "timesignature"):
                if options.get("preserve_score", key not in options):
                    continue
            if value not in (None, ""):
                data[key] = value
        data.update(caption=caption, duration=round(source.get("seconds") or source.get("duration") or 90),
                    seed=seed, abc=True, music=True)
        return self.start(data, background=background,
                          scope=source.get("scope", ""),
                          cover={"source": ident, "session": session, "score": source.get("score"),
                                 "from_audio": options.get("from_audio") is True,
                                 "file": str(source.get("file") or "")})

    def upload(self, path: Path, *, background: bool = True, scope: str = "") -> dict:
        path = Path(path).expanduser().resolve()
        if not path.is_file() or path.stat().st_size > 300 * 1024 * 1024:
            raise ValueError("нужен аудиофайл размером до 300 МБ")
        ident = "ace" + uuid.uuid4().hex[:20]
        now = time.time()
        job = {"id": ident, "status": "queued", "caption": path.stem, "lyrics": "",
               "created": now, "updated": now, "seconds": 0.0, "file": str(path), "operation": "upload",
               "url": "", "master_url": "", "midi": "", "midi_url": "", "score": "",
               "stems": [], "stem_status": "", "error": ""}
        if scope:
            job["scope"] = scope
        with self.lock:
            self._require_open()
            self.jobs[ident] = job
        if background:
            self._enqueue(ident, lambda: self._run_upload(ident, path), "upload")
        else:
            self._run_upload(ident, path)
        return self.get(ident)

    def _run_upload(self, ident: str, path: Path) -> None:
        try:
            with heavy_job(self.home, "загрузка референса ACE-Music"), \
                    VramLoan(self.models, lambda text: self.log.info("%s", text), required=True):
                try:
                    self.service.start()
                    made = self.transport.upload(path, "elysium")
                    session = str(made.get("id") or "")
                    if len(session) != 32:
                        raise AceError("ACE не принял референс")
                    self._update(ident, session=session, status="complete")
                    self._save(ident)
                finally:
                    self.service.stop()
        except Exception as error:                       # noqa: BLE001
            self._update(ident, status="failed", error=str(error)[:1200])
            self._save(ident)

    def separate_stems(self, ident: str, *, background: bool = True) -> dict:
        with self.lock:
            self._require_open()
            job = self.get(ident)
            if job.get("stem_status") == "running":
                return job
            if job.get("stems") and job.get("stem_recipe") == "float-v1" and all(
                    Path(row["path"]).is_file() for row in job["stems"]):
                return job
            if not job.get("file") or job.get("status") != "complete" or job.get("midi_status") == "running":
                raise ValueError("для стемов нужен готовый свободный трек")
            self._update(ident, stem_status="running", operation="stems", error="", midi_status="")
        if background:
            self._enqueue(ident, lambda: self._run_stems(ident), "stems")
        else:
            self._run_stems(ident)
        return self.get(ident)

    def _run_stems(self, ident: str) -> None:
        try:
            with heavy_job(self.home, "разложение музыки на стемы"), \
                    VramLoan(self.models, lambda text: self.log.info("%s", text), required=True):
                rows = self.stemmer.separate(ident, Path(self.get(ident)["file"]))
            self._update(ident, stems=rows, stem_status="complete", stem_recipe="float-v1")
        except Exception as error:                       # noqa: BLE001 - Expose the error on the card and in the log
            self.log.warning("стемы не получены: %s", error)
            self._update(ident, stem_status="failed", error=str(error)[:1200])
        self._save(ident)

    def _transcribe(self, session: str, audio: Path | None = None,
                    out: Path | None = None) -> dict:
        from .cover import CoverSetup
        setup = CoverSetup(self.home)
        setup.ensure(self.transport)
        try:
            return self.transport.call("POST", f"/api/sessions/{session}/score",
                                       {"install": True}, timeout=1800)
        except AceError as error:
            if audio is None or "CUDA out of memory" not in str(error):
                raise
            self.log.info("SheetSage2 не хватило VRAM; транскрибирую на CPU")
            return setup.transcribe_cpu(audio, out or self.folder / "sheetsage-cpu")

    def start_midi(self, ident: str, *, audio: bool = False) -> dict:
        with self.lock:
            self._require_open()
            job = self.get(ident)
            if job.get("midi_status") == "running":
                return job
            if job.get("status") != "complete" or job.get("stem_status") == "running":
                raise ValueError("для MIDI нужен готовый свободный трек")
            if audio and not job.get("file"):
                raise ValueError("для расшифровки нужна запись")
            self._update(ident, operation="midi", midi_status="running", error="", stem_status="" if
                         job.get("stem_status") == "failed" else job.get("stem_status", ""))
            self._enqueue(ident, lambda: self._run_midi(ident, audio), "midi")
            return self.get(ident)

    def _run_midi(self, ident: str, audio: bool) -> None:
        try:
            if audio:
                from .cover import audio_midi
                with heavy_job(self.home, "MIDI с записи"):
                    path = audio_midi(self.folder, ident, Path(self.get(ident)["file"]),
                                      home=self.home)
                self._update(ident, audio_midi=str(path))
            else:
                self.export_midi(ident)
            self._update(ident, midi_status="complete")
        except Exception as error:  # noqa: BLE001 - Show background export failures in the studio
            self.log.warning("MIDI: %s", error)
            self._update(ident, midi_status="failed", error=str(error)[:1200])
        self._save(ident)

    def export_midi(self, ident: str) -> dict:
        from .cover import _check_midi

        job = self.get(ident)
        if job.get("midi") and Path(job["midi"]).is_file():
            try:
                _check_midi(Path(job["midi"]))
            except AceError as error:
                self.log.warning("ACE MIDI %s: %s", ident, error)
            else:
                return job
        session = str(job.get("session") or "")
        if not session or job.get("status") != "complete":
            raise ValueError("MIDI доступен после завершения генерации")
        with heavy_job(self.home, "экспорт партитуры ACE-Music"), \
                VramLoan(self.models, lambda text: self.log.info("%s", text), required=True):
            try:
                self.service.start()
                scored: dict = {}
                if not job.get("score"):
                    scored = self._transcribe(session, Path(job["file"]),
                                              self.folder / f"{ident}-sheet")
                self.folder.mkdir(parents=True, exist_ok=True)
                target = self.folder / f"{ident}.mid"
                with tempfile.TemporaryDirectory(dir=self.folder) as tmp:
                    candidate = Path(tmp) / target.name
                    cpu_midi = Path(scored.get("midi") or "")
                    if cpu_midi.is_file():
                        shutil.copyfile(cpu_midi, candidate)
                    else:
                        binary = getattr(self.service, "binary", None) or AceService(self.home, self.log).binary
                        done = subprocess.run(
                            [str(binary), "score", session, "--format", "midi", "-o", str(candidate)],
                            capture_output=True, encoding="utf-8", errors="replace", timeout=900)
                        if done.returncode or not candidate.is_file():
                            detail = (done.stderr or done.stdout or "").strip()
                            raise AceError("MIDI не экспортирован: " + (detail[-800:] or "нет партитуры"))
                    _check_midi(candidate)
                    candidate.replace(target)
                self._update(ident, score=job.get("score") or str(scored.get("abc") or ""),
                             midi=str(target), midi_url=f"/music/{target.name}")
                self._save(ident)
            finally:
                self.service.stop()
        return self.get(ident)

    def get(self, ident: str) -> dict:
        with self.lock:
            if ident not in self.jobs:
                path = self.folder / f"{ident}.json"
                if not ident.startswith("ace") or Path(ident).name != ident or not path.is_file():
                    raise ValueError("нет такой генерации музыки")
                self.jobs[ident] = self._read(path)
            return dict(self.jobs[ident])

    def measure_audio(self, ident: str, *, soft: bool = False) -> dict:
        from .listening import measure

        return measure(self.listening_file(ident, soft=soft))

    def listening_file(self, ident: str, *, soft: bool = False) -> Path:
        from .listening import soft_preview
        job = self.get(ident)
        if job["status"] != "complete" or job.get("operation") == "upload" or not job.get("file"):
            raise ValueError("Нет готовой записи")
        path = self.folder / f"{ident}.mp3"
        if soft:
            path = soft_preview(path.with_suffix(".flac"))
        if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= 30_000_000:
            raise ValueError("Запись недоступна")
        return path

    def list(self) -> list[dict]:
        rows = {path.stem: self._read(path) for path in self.folder.glob("ace*.json")
                if self.folder.is_dir()}
        with self.lock:
            rows.update({key: dict(value) for key, value in self.jobs.items()})
        return sorted(rows.values(), key=lambda row: row.get("created", 0), reverse=True)

    def stop(self, ident: str) -> dict:
        with self.lock:
            job = self.get(ident)
            session = job.get("session")
            if job["status"] not in {"queued", "running"} or job.get("phase") == "saving" or job.get("operation") == "upload":
                return job
            if job["status"] == "queued" and creative.cancel(ident, {job.get("scope", "")}):
                return self.get(ident)
            self._update(ident, status="stopping" if session else "stopped", cancelled=True)
        if session:
            self.transport.call("POST", f"/api/sessions/{session}/stop", {})

        return self.get(ident)

    def _run(self, ident: str, request: dict, retake: dict | None = None,
             cover: dict | None = None) -> None:
        try:
            self._check_cancelled(ident)
            with heavy_job(self.home, "генерация музыки ACE-Music"):
                recording = None
                if cover and cover.get("from_audio"):
                    from .cover import recording_score
                    self._update(ident, status="running", phase="score")
                    recording = recording_score(self.folder, cover["source"], Path(cover["file"]),
                                                home=self.home)
                    self._check_cancelled(ident)
                with VramLoan(self.models, lambda text: self.log.info("%s", text), required=True):
                    try:
                        self.service.start()
                        self._check_cancelled(ident)
                        self._update(ident, status="running", phase="score" if cover else "music")
                        if cover:
                            transcribed = recording or ({"abc": cover["score"]} if cover.get("score") else
                                           self._transcribe(cover["session"], Path(cover.get("file") or ""),
                                                            self.folder / f"{ident}-reference-sheet"))
                            request["score"] = str(transcribed.get("abc") or "").strip()
                            if not request["score"]:
                                raise AceError("Партитура пуста, кавер без исходной мелодии отменён")
                            request["duration"] = float(transcribed.get("seconds") or request["duration"])
                            self._update(ident, score=request["score"], duration=request["duration"], phase="music",
                                         score_warnings=transcribed.get("warnings", []))
                        self._check_cancelled(ident)
                        if retake:
                            body = {key: retake[key] for key in ("seconds", "seed") if key in retake}
                            made = self.transport.call(
                                "POST", f"/api/sessions/{retake['session']}/retake", body)
                        else:
                            made = self.transport.call("POST", "/api/sessions", request)
                        session = str(made.get("id") or "")
                        if len(session) != 32 or any(c not in "0123456789abcdef" for c in session):
                            raise AceError("ACE вернул неверный id песни")
                        options = made.get("options") or {}
                        self._update(ident, session=session, seed=options.get("seed", request.get("seed", 0)))
                        if self.get(ident).get("cancelled") or self._closed.is_set():
                            self._update(ident, cancelled=True)
                            self.transport.call("POST", f"/api/sessions/{session}/stop", {})
                            raise AceError("остановлено")
                        outcome = self._wait(ident, session)
                        with self.lock:
                            self._check_cancelled(ident)
                            if outcome == "paused":
                                # Retake needs the saved session, not a final audio download.
                                self._update(ident, status="paused")
                                self._save(ident)
                                return
                            self._update(ident, phase="saving")
                        if request.get("abc") and not self.get(ident).get("score"):
                            try:
                                scored = self._transcribe(session)
                                self._update(ident, score=str(scored.get("abc") or ""))
                            except (AceError, ValueError) as error:
                                self.log.warning("ABC-партитура не прочиталась: %s", error)
                        values: dict[str, Any] = {"status": "complete", "error": ""}
                        if request.get("music", True):
                            values = {**values, **self._download(ident, session)}
                        self._update(ident, **values)
                        self._save(ident)
                    finally:

                        self.service.stop()
        except Exception as error:                       # noqa: BLE001 - Keep the error on the job card
            if self.get(ident).get("cancelled") or self.get(ident)["status"] == "stopped":
                self._update(ident, status="stopped", error="")
                self._save(ident)
                return
            self.log.warning("ACE генерация не удалась: %s", error)
            self._update(ident, status="failed", error=str(error)[:1600])
            self._save(ident)

    def _download(self, ident: str, session: str) -> dict:
        self.folder.mkdir(parents=True, exist_ok=True)
        master = self.folder / f"{ident}.flac"
        preview = self.folder / f"{ident}.mp3"
        for path, kind in ((master, "flac"), (preview, "mp3")):
            audio = self.transport.call("GET", f"/api/sessions/{session}/{kind}", raw=True)
            temporary = path.with_suffix(".tmp")
            temporary.write_bytes(audio)
            temporary.replace(path)
        return {"file": str(master), "url": f"/music/{preview.name}",
                "master_url": f"/music/{master.name}"}

    def _wait(self, ident: str, session: str) -> str:
        seen = 0
        while True:
            self._check_cancelled(ident)
            page = self.transport.call("GET", f"/api/sessions/{session}/events?since={seen}")
            self._check_cancelled(ident)
            for event in page.get("events") or []:
                seen = max(seen, int(event.get("seq") or 0))
                if event.get("event") == "audio":
                    rate = int(event.get("sample_rate") or 48000)
                    end = int(event.get("end") or 0)
                    self._update(ident, seconds=round(end / rate, 1))
                    if end and not self.get(ident).get("url"):
                        self._early_preview(ident, session, rate, end)
                if event.get("event") == "metadata":
                    metadata = event.get("metadata") or {}
                    self._update(ident, **{key: metadata[key] for key in (
                        "bpm", "keyscale", "timesignature", "language") if key in metadata})
                if event.get("event") == "abc_final" and str(event.get("text") or "").strip():
                    self._update(ident, score=str(event["text"]))
                if event.get("event") == "error":
                    self._update(ident, error=str(event.get("message") or ""))
            status = str(page.get("status") or "running")
            if status in {"complete", "paused"}:
                return status
            with self.lock:
                self._check_cancelled(ident)
                self._update(ident, status=status)
            if status in {"failed", "stopped"}:
                raise AceError(self.get(ident).get("error") or f"генерация: {status}")
            if self.pause:
                self._closed.wait(self.pause)

    def _early_preview(self, ident: str, session: str, rate: int, end: int) -> None:
        try:
            pcm = self.transport.call(
                "GET", f"/api/sessions/{session}/pcm?start=0&end={end}", raw=True)
            self.folder.mkdir(parents=True, exist_ok=True)
            target = self.folder / f"{ident}.mp3"
            temporary = target.with_suffix(".tmp")
            done = subprocess.run(
                ["ffmpeg", "-y", "-loglevel", "error", "-f", "f32le", "-ar", str(rate),
                 "-channel_layout", "stereo", "-i", "pipe:0", "-b:a", "320k", "-f", "mp3", str(temporary)],
                input=pcm, capture_output=True, timeout=120)
            if done.returncode == 0 and temporary.is_file():
                temporary.replace(target)
                self._update(ident, url=f"/music/{target.name}")
        except (OSError, ValueError, AceError, subprocess.SubprocessError) as error:
            self.log.info("раннее MP3-превью ACE не собралось: %s", error)

    def _update(self, ident: str, **values: Any) -> None:
        with self.lock:
            self.jobs[ident].update(values, updated=time.time())

    def _save(self, ident: str) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        with self.lock:
            job = self.get(ident)
            if job.get("midi_status") == "running":
                return
            temp = self.folder / f"{ident}.json.tmp"
            temp.write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")
            temp.replace(self.folder / f"{ident}.json")

    def _local_outputs(self, job: dict) -> None:
        """Bind generated files to this profile. Never probe the old absolute paths."""
        from .stems import NAMES

        ident = job["id"]

        def local(name: str) -> str:
            candidate = music_path(self.home, Path("generations") / name)
            return str(candidate) if candidate.is_file() else ""

        def saved(value: object) -> Path:
            return Path(str(value).replace("\\", "/"))

        if job.get("operation") != "upload" and saved(job.get("file")).name == f"{ident}.flac":
            job["file"] = local(f"{ident}.flac")
            if not job["file"]:
                job.update(status="failed", master_url="", url="", error="В библиотеке нет мастера ACE")
        for field, name in (("midi", f"{ident}.mid"), ("audio_midi", f"{ident}-audio/transcription.mid")):
            if job.get(field):
                job[field] = local(name)
                if not job[field]:
                    if field == "midi":
                        job["midi_url"] = ""
                    job["midi_status"] = "failed"
        if not job.get("stems"):
            return
        if not isinstance(job["stems"], list):
            raise ValueError("Invalid ACE stems")
        for row in job["stems"]:
            if not isinstance(row, dict) or row.get("name") not in NAMES:
                raise ValueError("Invalid ACE stem")
            parts = saved(row.get("path")).parts
            layout = "htdemucs" if len(parts) >= 3 and parts[-3] == "htdemucs" else "float"
            row["path"] = local(f"stems/{layout}/{ident}/{row['name']}.wav")
        if not all(row["path"] for row in job["stems"]):
            job.update(stems=[], stem_status="failed")

    def _read(self, path: Path) -> dict:
        try:
            receipt = music_path(self.home, Path("generations") / path.name)
            job = json.loads(receipt.read_text(encoding="utf-8"))
            if not isinstance(job, dict) or job.get("id") != path.stem or not isinstance(job.get("status"), str):
                raise ValueError("Invalid ACE receipt")
            created = job.get("created", 0)
            if not isinstance(created, (float, int)) or not math.isfinite(created):
                job["created"] = 0
            if job["status"] in ("queued", "running", "stopping"):
                job.update(status="stopped", error="Генерация прервана при перезапуске")
            for key in ("stem_status", "midi_status"):
                if job.get(key) == "running":
                    job[key] = "failed"
            self._local_outputs(job)
            return job
        except (OSError, ValueError, OverflowError, RecursionError):
            return {"id": path.stem, "status": "failed", "error": "паспорт не читается"}
