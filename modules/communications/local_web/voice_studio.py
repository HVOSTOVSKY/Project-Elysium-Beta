'Elysium'
from __future__ import annotations

import base64
import binascii
import io
import json
import re
import secrets
import subprocess
import tempfile
import threading
import time
import wave
from pathlib import Path
from typing import Any

from ely.core.creative import creative
from ely.core.studio_store import atomic_write, write_guard
from ely.i18n import pack, profile_locale

from .avatar import chunks_for_voice

ID = re.compile(r"^vs[0-9a-f]{6,16}$")
SAVED_ID = re.compile(r"^sv[0-9a-f]{6,16}$")
TEXT_LIMIT = 20_000

SAMPLE_LIMIT = 8 * 1024 * 1024

def _speech_labels(studio):
    return pack(profile_locale(getattr(getattr(studio, "ctx", None), "cfg", None)))["speech"]


class VoiceStudioMixin:
    """Handle action requests to POST /api/voice/studio."""

    app: Any
    ctx: Any
    log: Any
    _vs_lock = threading.Lock()

    @property
    def _vs_jobs(self) -> dict[str, dict]:
        return self.__dict__.setdefault("_voice_jobs", {})

    def _start_voice(self, total: int) -> str:
        with self._vs_lock:
            jobs = self._vs_jobs
            finished = [key for key, row in jobs.items() if row["state"] != "идёт"]
            for key in finished[:-127]:
                del jobs[key]
            job = f"vs{secrets.token_hex(8)}"
            jobs[job] = {"state": "идёт", "done": 0, "total": total, "error": "", "item": None}
            return job

    def _tts(self) -> Any:
        tts = self.app.registry.services.get("tts")
        if tts is None or not tts.ready():
            raise ValueError(_speech_labels(self)["missing"])
        return tts

    def _voice_studio_dir(self) -> Path:
        return Path(self._tts().out).parent / "voice-studio"

    def _cosy_engine(self) -> Any:
        engine = getattr(self, "_cosy", None)
        if engine is None:
            from plugins.tts.cosyvoice import CosyVoiceEngine
            engine = CosyVoiceEngine(Path(self.ctx.cfg.paths.home), self.log,
                                     options=getattr(self.ctx.cfg, "tts", None),
                                     models=self.app.registry.services.get("models"))
            self._cosy = engine
        return engine

    @staticmethod
    def _voice_join(parts: list[Path], out: Path) -> None:
        """Join speech segments into a single 64 kbps Opus recording in an Ogg container."""
        if len(parts) == 1 and parts[0].suffix == ".ogg":
            with parts[0].open("rb") as src:
                if src.read(4) == b"OggS":
                    out.write_bytes(b"OggS" + src.read())
                    return
        listing = out.with_suffix(".txt")
        paths = [str(p.resolve()) for p in parts]
        if any("\n" in path or "\r" in path for path in paths):
            raise ValueError("Перенос строки в имени звукового файла")
        quoted = [path.replace("'", "'\\''") for path in paths]
        listing.write_text("".join(f"file '{path}'\n" for path in quoted), encoding="utf-8")
        try:
            done = subprocess.run(
                ["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing),
                 "-c:a", "libopus", "-b:a", "64k", str(out)],
                capture_output=True, text=True, timeout=600)
        finally:
            listing.unlink(missing_ok=True)
        if done.returncode != 0 or not out.is_file():
            raise ValueError(f"не склеилось: {done.stderr.strip()[:200]}")

    @staticmethod
    def _voice_seconds(path: Path) -> float:
        done = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                               "-of", "default=nw=1:nk=1", str(path)],
                              capture_output=True, text=True, timeout=30)
        try:
            return round(float(done.stdout.strip()), 1)
        except ValueError:
            return 0.0

    @staticmethod
    def _voice_trash(path: Path) -> None:
        subprocess.run(["gio", "trash", str(path)], capture_output=True, timeout=30)

    def voice_studio(self, data: dict) -> dict:
        action = str(data.get("action") or "")
        handler = {"voices": self._vs_voices, "say": self._vs_say, "job": self._vs_job,
                   "list": self._vs_list, "delete": self._vs_delete,
                   "transcribe_sample": self._vs_transcribe_sample,
                   "save_sample": self._vs_save_sample, "revoice": self._vs_revoice}.get(action)
        if handler is None:
            raise ValueError(f"нет действия «{action[:30]}»")
        return handler(data)

    @staticmethod
    def _vs_engine(tts: Any) -> str:
        return str(getattr(tts, "engine", None) or "zonos")

    def _vs_voices(self, _data: dict) -> dict:
        tts = self._tts()

        engine = self._vs_engine(tts)
        moods = getattr(tts, "moods", None)
        heard = getattr(tts, "mood_voices", None)
        def public_key(key):
            return "eliza" if key == "элиза-живой" else key

        return {"voices": [{"key": public_key(k), "title": t} for k, t in tts.voices()] + self._vs_saved_rows(),
                "current": public_key(str(getattr(tts, "voice", "") or "")),
                "current_engine": engine,
                "engines": [
                    {"key": engine, "title": engine, "available": tts.ready(),
                     "note": _speech_labels(self)["primary"]},
                    {"key": "cosyvoice", "title": "CosyVoice3",
                     "available": self._cosy_engine().available(),
                     "device": self._cosy_engine().device(),
                     "note": _speech_labels(self)["studio"]},
                ],
                "moods": [{"key": k, "title": t} for k, t in (moods() if moods else [])],
                "mood_voices": [public_key(k) for k in heard()] if heard else [],

                "sample_ok": bool(getattr(tts, "clones", lambda: False)()
                                  or self._cosy_engine().available())}

    @staticmethod
    def _vs_sample(data: dict, *, source_audio: bool = False) -> bytes | None:
        """Decode a base64 WAV reference or return None if no sample was supplied."""
        raw = str(data.get("sample") or "")
        if not raw:
            return None
        try:
            got = base64.b64decode(raw, validate=True)
        except (binascii.Error, ValueError):
            raise ValueError("образец голоса пришёл битым") from None
        if not got.startswith(b"RIFF") or got[8:12] != b"WAVE":
            raise ValueError("образец голоса — не WAV (десктоп переводит его сам)")
        if len(got) > SAMPLE_LIMIT:
            raise ValueError("образец голоса больше 8 МБ — хватит 10–20 секунд речи")
        limit = 120 if source_audio else 30
        try:
            with wave.open(io.BytesIO(got)) as stream:
                if stream.getnframes() > limit * stream.getframerate():
                    raise ValueError(f"Выбери фрагмент до {limit} секунд")
        except (wave.Error, EOFError) as error:
            raise ValueError("Не удалось прочесть WAV") from error
        return got

    def _vs_transcribe_sample(self, data: dict) -> dict:
        sample = self._vs_sample(data)
        if sample is None:
            raise ValueError("сначала дай образец голоса")
        stt = self.app.registry.services.get("stt")
        if stt is None:
            raise ValueError("распознавание речи не поднято (плагин stt)")
        home = self._voice_studio_dir() / ".tmp"
        home.mkdir(parents=True, exist_ok=True)
        path = home / f"stt-{time.time_ns():x}.wav"
        try:
            path.write_bytes(sample)
            text = str(stt.transcribe(path) or "").strip()
        finally:
            path.unlink(missing_ok=True)
        if not text:
            raise ValueError("речь в образце не распозналась — запиши её явнее")
        return {"text": text}

    def _vs_saved_rows(self) -> list[dict]:
        home = self._voice_studio_dir() / "voices"
        rows = []
        for path in home.glob("sv*.json") if home.is_dir() else []:
            try:
                card = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            key = f"saved:{path.stem}"
            if SAVED_ID.match(path.stem):
                rows.append({"key": key, "title": str(card.get("name") or path.stem),
                             "sample_text": str(card.get("sample_text") or "")})
        rows.sort(key=lambda row: row["title"].lower())
        return rows

    def _vs_saved(self, key: str) -> tuple[Path, dict]:
        ident = key.removeprefix("saved:")
        if not SAVED_ID.match(ident):
            raise ValueError("нет такого сохранённого голоса")
        home = self._voice_studio_dir() / "voices"
        path, card_path = home / f"{ident}.wav", home / f"{ident}.json"
        if not path.is_file() or not card_path.is_file():
            raise ValueError("сохранённый голос не найден")
        return path, json.loads(card_path.read_text(encoding="utf-8"))

    def _vs_save_sample(self, data: dict) -> dict:
        sample = self._vs_sample(data)
        if sample is None:
            raise ValueError("сначала дай образец голоса")
        home = self._voice_studio_dir() / "voices"
        home.mkdir(parents=True, exist_ok=True)
        name = re.sub(r"[\x00-\x1f]", "", str(data.get("sample_name") or "Свой голос"))[:60]
        sample_text = str(data.get("sample_text") or "").strip()[:2000]
        if not sample_text:
            sample_text = self._vs_transcribe_sample(data)["text"]
        ident = f"sv{secrets.token_hex(8)}"
        with write_guard(home):
            if sum(1 for _ in home.glob("sv*.wav")) >= 32:
                raise ValueError("В библиотеке уже 32 голоса. Освободи место в папке студии.")
            audio = home / f"{ident}.wav"
            atomic_write(audio, sample)
            try:
                atomic_write(audio.with_suffix(".json"), json.dumps(
                    {"name": name, "sample_text": sample_text, "at": time.time()}, ensure_ascii=False))
            except OSError:
                audio.unlink(missing_ok=True)
                raise
        return {"key": f"saved:{ident}", "title": name, "sample_text": sample_text}

    @staticmethod
    def _vs_tune(data: dict) -> dict | None:
        """Read delivery overrides or return None to use the engine defaults."""
        tune = {}
        for key, low, high in (("tempo", -2.0, 2.0), ("expressive", 0.0, 5.0)):
            if data.get(key) is None:
                continue
            try:
                tune[key] = max(low, min(high, float(data[key])))
            except (TypeError, ValueError):
                raise ValueError(f"ручка «{key}» — не число") from None
        return tune or None

    @staticmethod
    def _cosy_voice(voice: str) -> str:
        if voice not in ("", "eliza", "элиза-живой"):
            raise ValueError("Для CosyVoice3 выбери Элизу или сохранённый образец")
        return "eliza"

    def _enqueue_voice(self, job, *args):
        state = self._vs_jobs[job]
        try:
            creative.submit(job, "voice", "", lambda: self._vs_run(job, *args),
                            lambda: state.update(state="отменено", error="Отменено"))
        except (ValueError, RuntimeError):
            with self._vs_lock:
                self._vs_jobs.pop(job, None)
            raise

    def _vs_say(self, data: dict) -> dict:
        tts = self._tts()
        text = str(data.get("text") or "").strip()
        if len(text) > TEXT_LIMIT:
            raise ValueError(_speech_labels(self)["limit"].format(limit=TEXT_LIMIT))
        mood = str(data.get("mood") or "")[:30]

        segments = (tts.mood_segments(text, mood) if hasattr(tts, "mood_segments")
                    else [(mood, text)])
        parts = [(m, piece) for m, seg in segments for piece in chunks_for_voice(seg)]
        if not parts:
            raise ValueError(_speech_labels(self)["empty"])
        voice = str(data.get("voice") or "")
        primary = self._vs_engine(tts)
        engine = str(data.get("engine") or primary)
        if engine not in ("zonos", "cosyvoice", primary):
            raise ValueError(f"нет такого движка: {engine[:30]}")
        if engine == "zonos" and voice and not voice.startswith("saved:"):
            keys = dict(tts.voices())
            if voice == "eliza" and "элиза-живой" in keys:
                voice = "элиза-живой"
            if voice not in keys:
                raise ValueError(f"нет такого голоса: {voice[:40]}")
        if engine == "cosyvoice" and not self._cosy_engine().available():
            raise ValueError("CosyVoice3 не установлен")
        sample = self._vs_sample(data)
        sample_text = str(data.get("sample_text") or "").strip()[:2000]
        name = re.sub(r"[\x00-\x1f]", "", str(data.get("sample_name") or "образец"))[:60]
        if voice.startswith("saved:"):
            saved_path, saved_card = self._vs_saved(voice)
            if sample is None:
                sample = saved_path.read_bytes()
                name = str(saved_card.get("name") or name)
            sample_text = sample_text or str(saved_card.get("sample_text") or "")
        if engine == "cosyvoice" and sample is None:
            voice = self._cosy_voice(voice)
        if engine == "cosyvoice" and sample is not None and not sample_text:
            sample_text = self._vs_transcribe_sample(data)["text"]
        if sample is not None and engine == "zonos" and not getattr(tts, "clones", lambda: False)():
            raise ValueError("говорить по образцу умеет только живой движок (ZONOS3) — он не установлен")
        extra = {"sample": sample, "sample_name": name if sample is not None else "",
                 "sample_text": sample_text, "engine": engine,
                 "tune": self._vs_tune(data)}
        total = len(parts)
        job = self._start_voice(total)
        self._enqueue_voice(job, text, parts, voice or tts.voice, extra)
        return {"job": job, "total": total}

    def _vs_revoice(self, data: dict) -> dict:
        tts = self._tts()
        source = self._vs_sample({"sample": data.get("source")}, source_audio=True)
        if source is None:
            raise ValueError("для Revoice нужна исходная запись речи")
        voice = str(data.get("voice") or "")
        sample = self._vs_sample(data)
        name = re.sub(r"[\x00-\x1f]", "", str(data.get("sample_name") or "образец"))[:60]
        if voice.startswith("saved:"):
            saved_path, saved_card = self._vs_saved(voice)
            if sample is None:
                sample = saved_path.read_bytes()
                name = str(saved_card.get("name") or name)
        if sample is None:
            voice = self._cosy_voice(voice)
        source_name = re.sub(r"[\x00-\x1f]", "", str(data.get("source_name") or "исходник"))[:60]
        extra = {"sample": sample, "sample_name": name if sample is not None else "",
                 "source": source, "source_name": source_name, "engine": "revoice", "tune": None}
        job = self._start_voice(1)
        self._enqueue_voice(job, source_name, [], voice or tts.voice, extra)
        return {"job": job, "total": 1}

    def _vs_run(self, job: str, text: str, parts: list[tuple[str, str]], voice: str,
                extra: dict | None = None) -> None:
        state = self._vs_jobs[job]
        extra = extra or {}
        files: list[Path] = []
        sample: Path | None = None
        source: Path | None = None
        outcome: dict[str, Any] = {}
        try:
            tts = self._tts()
            home = self._voice_studio_dir()
            home.mkdir(parents=True, exist_ok=True)
            if extra.get("sample"):

                (home / ".tmp").mkdir(exist_ok=True)
                sample = home / ".tmp" / f"{job}-sample.wav"
                sample.write_bytes(extra["sample"])
            kw: dict[str, Any] = {}
            if sample is not None:
                kw["sample"] = sample
            if extra.get("source"):
                (home / ".tmp").mkdir(exist_ok=True)
                source = home / ".tmp" / f"{job}-source.wav"
                source.write_bytes(extra["source"])
            if extra.get("tune"):
                kw["tune"] = extra["tune"]
            if extra.get("engine") == "revoice":
                assert source is not None
                said = self._cosy_engine().revoice(
                    source, home / ".tmp" / f"{job}-revoice.ogg", sample=sample)
                files.append(Path(said))
                state["done"] = 1
            elif extra.get("engine") == "cosyvoice":
                for n, (mood, part) in enumerate(parts):
                    said = self._cosy_engine().speak(
                        part, home / ".tmp" / f"{job}-cosy-{n}.wav", sample=sample,
                        prompt_text=extra.get("sample_text") or "",
                        tune=extra.get("tune"), mood=mood)
                    files.append(Path(said))
                    state["done"] += 1
            else:
                for n, (mood, part) in enumerate(parts):
                    if sample is not None:
                        kw["sample_last"] = n == len(parts) - 1
                    said = tts.speak(part, voice=voice, mood=mood, **kw) if mood \
                        else tts.speak(part, voice=voice, **kw)
                    files.append(Path(said))
                    state["done"] += 1
            with tempfile.TemporaryDirectory(dir=home, prefix=".joining-") as temp:
                out = Path(temp) / f"{job}.ogg"
                self._voice_join(files, out)
                card = {"id": job, "text": text, "voice": "" if sample else voice,
                        "engine": extra.get("engine") or "zonos", "at": time.time(),
                        "seconds": self._voice_seconds(out)}
                if sample is not None:
                    card["sample_name"] = extra.get("sample_name") or "образец"
                if extra.get("tune"):
                    card["tune"] = extra["tune"]
                item = self._vs_row(card)
                meta = out.with_suffix(".json")
                meta.write_text(json.dumps(card, ensure_ascii=False), encoding="utf-8")
                final = home / out.name
                out.replace(final)
                try:
                    meta.replace(home / meta.name)
                except OSError:
                    final.unlink(missing_ok=True)
                    raise
            outcome = {"state": "готово", "item": item}
        except Exception as fault:                       # noqa: BLE001 - Return the error to the studio without terminating the worker
            self.log.warning("озвучка Студии сорвалась: %s", fault)
            outcome = {"state": "ошибка", "error": str(fault)[:300]}
        finally:
            if sample is not None and outcome.get("state") == "ошибка" and extra.get("engine") not in ("cosyvoice", "revoice"):
                try:
                    tts.end_sample(sample)
                except Exception as error:                # noqa: BLE001 - Preserve the original error on cleanup failure
                    self.log.warning("сеанс образца не закрылся: %s", error)
            for f in files:
                try:
                    f.unlink(missing_ok=True)
                except OSError as error:
                    self.log.warning("кусок озвучки не удалился: %s", error)
                    outcome = {"state": "ошибка", "error": f"временный звук не удалился: {error}"}
            for temporary in (source, sample):
                if temporary is None:
                    continue
                try:
                    temporary.unlink(missing_ok=True)
                except OSError as error:
                    self.log.warning("временный файл озвучки не удалился: %s", error)
                    outcome = {"state": "ошибка", "error": f"временный файл не удалился: {error}"}

            with self._vs_lock:
                state.update(outcome)

    def _vs_row(self, card: dict) -> dict:
        engine = card.get("engine") or "zonos"
        titles = dict(self._tts().voices())
        if engine == "revoice":
            title = "Revoice · " + (f"по образцу «{card['sample_name']}»" if card.get("sample_name")
                                    else "Элиза")
        elif engine == "cosyvoice":
            title = "CosyVoice3 · " + (f"по образцу «{card['sample_name']}»"
                                       if card.get("sample_name") else "Элиза")
        else:
            title = (f"по образцу «{card['sample_name']}»" if card.get("sample_name")
                     else titles.get(card.get("voice"), card.get("voice") or ""))
        return {"id": card["id"], "text": str(card.get("text") or "")[:400],
                "voice": card.get("voice") or "", "voice_title": title, "engine": engine,
                "at": card.get("at") or 0, "seconds": card.get("seconds") or 0}

    def _vs_job(self, data: dict) -> dict:
        ident = str(data.get("job") or "")
        with self._vs_lock:
            job = self._vs_jobs.get(ident)
            if job is None:
                raise ValueError("нет такой озвучки")
            snapshot = dict(job)
        return dict(snapshot, position=creative.position(ident))

    def _vs_list(self, data: dict) -> dict:
        home = self._voice_studio_dir()
        cards = []
        for path in home.glob("vs*.json") if home.is_dir() else []:
            audio = path.with_suffix(".ogg")
            if (not ID.fullmatch(path.stem) or path.is_symlink()
                    or audio.is_symlink() or not audio.is_file()):
                continue
            try:
                card = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if (isinstance(card, dict) and card.get("id") == path.stem
                    and isinstance(card.get("voice", ""), str)
                    and all(type(card.get(k, 0)) in (float, int) and 0 <= card.get(k, 0) < 1e15
                            for k in ("at", "seconds"))):
                cards.append(card)
        cards.sort(key=lambda c: c.get("at") or 0, reverse=True)
        limit = max(1, min(200, int(data.get("limit") or 60)))
        return {"items": [self._vs_row(c) for c in cards[:limit]], "total": len(cards),
                "directory": str(home.absolute())}

    def _vs_file(self, item: str) -> Path:
        if not ID.fullmatch(item):
            raise ValueError("нет такой записи")
        path = self._voice_studio_dir() / f"{item}.ogg"
        if path.is_symlink() or not path.is_file():
            raise ValueError("нет такой записи")
        return path

    def _vs_delete(self, data: dict) -> dict:
        path = self._vs_file(str(data.get("id") or ""))
        self._voice_trash(path)
        if path.with_suffix(".json").is_file():
            self._voice_trash(path.with_suffix(".json"))
        return {"ok": True}

    def voice_audio(self, job_id: str, n: int) -> tuple[bytes, str] | None:
        """Return a full studio recording for a vs ID or one avatar speech fragment."""
        if ID.match(job_id):
            try:
                return self._vs_file(job_id).read_bytes(), "audio/ogg"
            except (ValueError, OSError):
                return None
        parent = getattr(super(), "voice_audio", None)
        return parent(job_id, n) if parent else None
