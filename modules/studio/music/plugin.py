"""Let Eliza compose directly with notes and tracks in the score editor."""
from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import time
import wave
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time_ns
from typing import Any

import numpy as np

from ely.core.music_root import music_path
from ely.core.studio_store import write_guard
from ely.kernel import Context, Manifest, Plugin, tool

from . import hearing, midi, notation, theory
from .panel import PanelMixin
from .piece import DRUMS, INSTRUMENTS, VST, Note, Piece, Shelf, Track
from .synth import render as synth_render
from .synth import write_wav

MAX_BARS = 400

def _bars(text: str, piece: Piece) -> tuple[int, int] | None:
    """Parse a closed, single, open or empty bar range into inclusive endpoints."""
    text = (text or "").strip().replace("–", "-").replace("—", "-")
    if not text:
        return None
    m = re.fullmatch(r"(\d+)\s*(?:-\s*(\d*))?", text)
    if not m:
        raise ValueError(f"такты пишутся как «5» или «5-8», а не «{text}»")
    first = int(m.group(1))
    last = int(m.group(2)) if m.group(2) else (piece.bars() if "-" in text else first)
    if first < 1 or last < first or last > MAX_BARS:
        raise ValueError(f"такты {first}–{last} вне пьесы")
    return first, last

def _span(piece: Piece, bars: tuple[int, int] | None) -> tuple[float, float]:
    if not bars:
        return 0.0, piece.bars() * piece.bar_len
    return (bars[0] - 1) * piece.bar_len, bars[1] * piece.bar_len

def _cut(track: Track, lo: float, hi: float) -> None:

    kept = []
    for n in track.notes:
        if n.end <= lo + 1e-6 or n.start >= hi - 1e-6:
            kept.append(n)
            continue
        if n.start < lo:
            kept.append(Note(n.pitch, n.start, lo - n.start, n.vel))
        if n.end > hi:
            kept.append(Note(n.pitch, hi, n.end - hi, n.vel))
    track.notes = kept

class MusicPlugin(PanelMixin, Plugin):
    manifest = Manifest(name="music", version="0.1.0", provides=[
        "tool:music_pieces", "tool:music_new", "tool:music_show",
        "tool:music_write", "tool:music_change", "tool:music_analyze",
        "tool:music_chord", "tool:music_listen", "tool:music_midi",
        "tool:music_history", "tool:music_patch", "tool:music_samples",
        "tool:music_clip", "tool:music_vst", "tool:music_instrument", "tool:music_ace"])

    @staticmethod
    def sketch_api():
        from . import native
        from .creative import arrangement

        return native, arrangement

    def setup(self, ctx: Context) -> None:
        self.ctx, self.log = ctx, ctx.log
        self.app: Any = None
        self.home = Path(ctx.cfg.paths.home)
        from .ace import AceGenerator, AceService
        binary = (getattr(ctx.cfg, "music", None) or {}).get("ace_binary")
        service = AceService(self.home, self.log, Path(binary)) if binary else None
        self.ace = AceGenerator(self.home, self.log, service=service)
        self.shelf = Shelf(self.home)
        from .patch import PresetShelf
        from .samples import Library
        self.presets = PresetShelf(self.home)
        self.library = Library(self.home)
        from .faust import Instruments
        from .vst import VstRack
        self.vst = VstRack(self.home)
        self.ely = self.vst.ely = Instruments(self.home, self.vst)

    def teardown(self) -> None:
        ace = getattr(self, "ace", None)
        if ace is not None:
            ace.close()
        super().teardown()

    def _load(self, name: str) -> Piece:
        if not (name or "").strip():
            pieces = self.shelf.list()
            if not pieces:
                raise ValueError("пьес ещё нет — начни с music_new")
            return pieces[0]
        return self.shelf.find(name)

    def _save(self, piece: Piece, expect: float | None = None) -> Piece:
        if piece.bars() > MAX_BARS:
            raise ValueError(f"больше {MAX_BARS} тактов — разбей на части")
        return self.shelf.save(piece, expect)

    BANK_ORDER = ("generaluser", "musescore")

    def soundfonts(self) -> list[Path]:

        folder = self.home / "music" / "soundfonts"
        if not shutil.which("fluidsynth") or not folder.exists():
            return []
        banks = sorted(folder.glob("*.sf2")) + sorted(folder.glob("*.sf3"))

        def rank(path: Path) -> int:
            low = path.stem.lower()
            return next((i for i, w in enumerate(self.BANK_ORDER) if w in low),
                        len(self.BANK_ORDER))
        return sorted(banks, key=rank)

    def soundfont(self, name: str = "") -> Path | None:
        """Find a named sound bank with MuseScore aliases or use the first bank."""
        banks = self.soundfonts()
        low = (name or "").strip().lower()
        if low in ("оркестр", "orchestra"):
            low = "musescore"
        if low and low not in ("банк", "bank"):
            for bank in banks:
                if low in bank.stem.lower():
                    return bank
        return banks[0] if banks else None

    def render_files(self, piece: Piece, engine: str = "") -> dict:
        project = piece
        piece = project.song()
        self.shelf.path(piece.id)
        out = music_path(self.home, "renders")
        out.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=out, prefix=".render-") as scratch:
            wav = Path(scratch) / "audio.wav"
            audio, rate, used = self._render_audio(project, piece, engine, wav)
            mp3 = self._encode_preview(piece, wav)
            wav, mp3 = self._publish_preview(piece.id, wav, mp3)
        return {"wav": wav, "mp3": mp3, "audio": audio, "rate": rate,
                "engine": used, "piece": piece}

    def _render_audio(self, project: Piece, piece: Piece, engine: str, wav: Path):
        from . import native
        from .synth import RATE, read_wav

        if not engine and not any(t.instrument == VST and t.notes and not t.mute
                                  for t in piece.tracks):
            if binary := native.executable(self.home):
                try:
                    native.render(binary, project, self.home, wav)
                    if wav.is_symlink() or not wav.is_file():
                        raise ValueError("Expected a regular WAV file")
                    with wave.open(str(wav), "rb") as stream:
                        frames = stream.getnframes()
                        if (not frames or not stream.getframerate() or stream.getsampwidth() != 2
                                or stream.getnchannels() > 2):
                            raise ValueError("Expected nonempty 16-bit mono or stereo PCM")
                    audio, rate = read_wav(wav, stereo=True)
                    if len(audio) != frames:
                        raise ValueError("Incomplete WAV data")
                    return audio, rate, "движок студии"
                except (OSError, EOFError, ValueError, wave.Error, subprocess.SubprocessError) as fault:
                    self.log.warning("Рендер десктопа недоступен: %s", fault)
                    wav.unlink(missing_ok=True)

        audio, used = self._render_legacy(piece, engine, wav, time.strftime("%Y%m%d-%H%M%S"))
        if not len(audio):
            raise ValueError("Синтезатор не вернул звук")
        write_wav(wav, audio)
        return audio, RATE, used

    def _encode_preview(self, piece: Piece, wav: Path) -> Path | None:
        if not (encoder := shutil.which("ffmpeg")):
            return None
        mp3 = wav.with_suffix(".mp3")
        try:
            result = subprocess.run(
                [encoder, "-y", "-loglevel", "error", "-i", str(wav),
                 "-metadata", f"title={piece.title}", "-metadata", f"artist={piece.author}",
                 "-b:a", "192k", str(mp3)], capture_output=True, timeout=120,
            )
            if result.returncode == 0 and not mp3.is_symlink() and mp3.is_file() and mp3.stat().st_size:
                return mp3
            self.log.warning("Нет готового MP3, сохранён WAV (FFmpeg %s)", result.returncode)
        except (OSError, subprocess.SubprocessError) as fault:
            self.log.warning("MP3 недоступен, сохранён WAV: %s", fault)
        return None

    def _publish_preview(self, ident: str, wav: Path, mp3: Path | None) -> tuple[Path, Path | None]:
        """Rotate only completed previews carrying this score's exact marker."""
        out = music_path(self.home, "renders")
        if out != wav.parent.parent:
            raise ValueError("Папка рендеров изменилась")
        own = re.compile(re.escape(ident) + r"-[0-9]{8}-[0-9]{6}_r([0-9]{19})\.wav")
        with write_guard(out):
            previous = sorted(
                (int(match[1]), path) for path in out.iterdir()
                if (match := own.fullmatch(path.name)) and not path.is_symlink() and path.is_file()
            )
            serial = max(time_ns(), previous[-1][0] + 1 if previous else 0)
            stamp = time.strftime("%Y%m%d-%H%M%S")
            target = out / f"{ident}-{stamp}_r{serial:019d}.wav"
            encoded = target.with_suffix(".mp3")
            if any(p.is_symlink() or p.exists() for p in (target, encoded)):
                raise ValueError("Имя рендера уже занято")
            wav.replace(target)
            if mp3 is not None:
                try:
                    mp3.replace(encoded)
                except OSError as fault:
                    self.log.warning("Не удалось сохранить MP3: %s", fault)
                    mp3 = None
            for _, old in previous[:-2]:
                try:
                    for path in (old.with_suffix(".mp3"), old):
                        if not path.is_symlink():
                            path.unlink(missing_ok=True)
                except OSError as fault:
                    self.log.warning("Не удалось удалить старый рендер: %s", fault)
        return target, encoded if mp3 is not None else None

    def _render_legacy(self, piece: Piece, engine: str, wav: Path, stamp: str):
        from .piece import OWN
        from .soundfont import render_bank
        from .synth import finish

        bank = self.soundfont(engine) if engine != "синт" else None
        used = "встроенный синт"
        own = any(t.instrument in OWN and t.notes and not t.mute
                  for t in piece.tracks) or bool(piece.clips)
        gm_tracks = [t for t in piece.tracks if t.instrument not in OWN]
        audio = None
        if bank is not None and any(t.notes for t in gm_tracks):

            gm_piece = Piece.from_json({**piece.to_json(), "clips": [],
                                        "tracks": [t for t in piece.to_json()["tracks"]
                                                   if t["instrument"] not in OWN]})
            audio = render_bank(gm_piece, bank, wav.parent)
            if audio is not None:
                used = f"банк {bank.stem}"
        if audio is None:
            audio = synth_render(piece, library=self.library, normalize=False, vst=self.vst)
        elif own:
            rest = synth_render(piece, library=self.library, normalize=False, skip_gm=True,
                                vst=self.vst)
            if len(rest) > len(audio):
                audio = np.vstack([audio, np.zeros((len(rest) - len(audio), 2), np.float32)])
            audio[:len(rest)] += rest
            used += " + синт мастерской"
        return finish(audio), used

    def _send(self, path: Path, caption: str = "") -> str:
        from ely.core.scope import current_scope
        ctx = getattr(self, "ctx", None)
        if ctx is None:
            return f"файл: {path}"
        event = ctx.bus.emit("media.ready", paths=[str(path)], source="music",
                             scope=current_scope(), hook_timeout=60.0)
        sent = int(event.get("delivered", 0)) if event is not None else 0
        return "отправлено в чат" if sent else f"файл: {path}"

    @tool("Control ACE music generation. Use generate with caption, lyrics, duration and optional "
          "tempo, key and meter. Use status with job_id before collecting results. Other actions "
          "include list, cover, retake, upload and stems. Send audio or MIDI only on request.",
          side_effects=True)
    def music_ace(self, action: str, caption: str = "", lyrics: str = "",
                  duration: int | None = None, seed: str = "", bpm: float = 0,
                  keyscale: str = "", timesignature: int = 4, abc: bool = True,
                  score: str = "", steps: int = 0, redo: int = -1,
                  cfg_scale: float = -1, sampler: str = "", job_id: str = "",
                  seconds: float = 30, midi: bool = False, send: bool = True,
                  wait: bool = True, path: str = "") -> str:
        from ely.core.scope import current_scope
        self._ace_ready()
        scope = current_scope()
        personal = scope.startswith(("tg:", "telegram:"))
        if personal and action not in {"list", "generate", "upload"} and self.ace.get(job_id).get("scope") != scope:
            raise ValueError("Трек недоступен")
        if action == "list":
            rows = [j for j in self.ace.list() if not personal or j.get("scope") == scope][:8]
            return json.dumps(rows, ensure_ascii=False) if rows else "Генераций пока нет."
        if action == "status":
            return json.dumps(self.ace.get(job_id), ensure_ascii=False)
        if action == "generate":
            data: dict[str, str | int | float | None] = {"caption": caption, "lyrics": lyrics, "duration": duration,
                    "seed": seed, "keyscale": keyscale, "timesignature": timesignature,
                    "abc": abc, "score": score, "sampler": sampler}
            if bpm:
                data["bpm"] = bpm
            if steps:
                data["steps"] = steps
            if redo >= 0:
                data["redo"] = redo
            if cfg_scale >= 0:
                data["cfg_scale"] = cfg_scale
            job = self.ace.start(data, background=not wait, scope=scope if personal else "")
        elif action == "retake":
            job = self.ace.retake(job_id, seconds, seed, background=not wait)
        elif action == "midi":
            job = self.ace.export_midi(job_id)
        elif action == "stems":
            job = self.ace.separate_stems(job_id, background=not wait)
        elif action == "cover":
            job = self.ace.cover(job_id, caption, seed, background=not wait)
        elif action == "upload":
            job = self.ace.upload(Path(path), background=not wait, scope=scope if personal else "")
        else:
            raise ValueError("action: generate, retake, cover, upload, midi, stems, status или list")
        if midi and action != "midi" and job.get("status") == "complete":
            job = self.ace.export_midi(job["id"])
        delivery = ""
        if send and job.get("status") == "complete":
            target = Path(job["midi"]) if action == "midi" else Path(job["file"]).with_suffix(".mp3")
            if target.is_file():
                delivery = "\n" + self._send(target)
        return (f"ACE {job['status']}: {job['id']}\n{job.get('file') or 'аудио не запрошено'}"
                + (f"\nMIDI: {job['midi']}" if job.get("midi") else "")
                + (f"\nСтемы: {len(job['stems'])} WAV" if job.get("stems") else "") + delivery)

    @tool("List existing Euterpe compositions and their identifiers.")
    def music_pieces(self) -> str:
        pieces = self.shelf.list()
        if not pieces:
            return "пьес пока нет"
        return "\n".join(
            f"«{p.title}» [{p.id}] — {p.bars()} такт., {p.meter[0]}/{p.meter[1]}, "
            f"♩={p.tempo:g}, {p.key}, дорожки: "
            + ", ".join(f"{t.name} ({t.instrument})" for t in p.tracks)
            + f"; {p.author}, {time.strftime('%d.%m %H:%M', time.localtime(p.updated))}"
            for p in pieces[:30])

    @tool("Create a composition from title, key, meter, tempo, ABC notation and a short musical "
          "idea.", side_effects=True)
    def music_new(self, title: str, key: str = "C", meter: str = "4/4",
                  tempo: float = 96, abc: str = "", idea: str = "") -> str:
        theory.parse_key(key)
        num, _, den = meter.partition("/")
        piece = Piece(id=self.shelf.new_id(title), title=title.strip()[:80],
                      tempo=float(tempo), meter=(int(num), int(den or 4)),
                      key=theory.key_name(*theory.parse_key(key)),
                      notes_text=idea.strip(), author="Элиза")
        if abc.strip():
            notation.parse(_with_header(abc, piece), piece)
        self._save(piece, expect=0)
        return f"пьеса «{piece.title}» [{piece.id}] создана\n" + theory.report(piece.song())

    @tool("Inspect selected bars and tracks of a composition before editing.")
    def music_show(self, piece: str = "", bars: str = "", tracks: str = "") -> str:
        p = self._load(piece)
        span = _bars(bars, p)
        names = [t.strip() for t in tracks.split(",") if t.strip()] or None
        head = f"«{p.title}» [{p.id}]" + (f"\nзамысел: {p.notes_text}" if p.notes_text else "")
        return f"{head}\n\n{notation.write(p.song(), span, names)}\n{theory.report(p.song())}"

    @tool("Записать ноты в пьесу на ABC. Голоса — V:<id> name=\"Имя\" instr=тембр "
          "(тембры: " + ", ".join(INSTRUMENTS) + "); имя дорожки решает, в какую "
          "дорожку идут ноты (нет такой — создаётся). bars — «5-8»: ABC начинается с "
          "такта 5, и в названных дорожках эти такты переписываются; пусто — "
          "дорожки из ABC переписываются целиком. mode: replace (переписать), "
          "add (наложить поверх), append (дописать в конец пьесы). Другие "
          "дорожки не трогаются.", side_effects=True)
    def music_write(self, piece: str, abc: str, bars: str = "",
                    mode: str = "replace") -> str:
        p = self._load(piece)
        stamp = p.updated
        if mode not in ("replace", "add", "append"):
            raise ValueError("mode: replace, add или append")
        span = _bars(bars, p) if mode != "append" else None
        offset = p.bars() * p.bar_len if mode == "append" and any(
            t.notes for t in p.tracks) else _span(p, span)[0]
        scratch = Piece(id="_", title="", tempo=p.tempo, meter=p.meter, key=p.key)
        notation.parse(_with_header(abc, p), scratch, offset=offset)
        written = [t for t in scratch.tracks if t.notes]
        if not written:
            raise ValueError("в ABC нет нот")
        end = max(n.end for t in written for n in t.notes)
        lo = offset
        hi = _span(p, span)[1] if span else (end if mode != "replace" else float("inf"))
        report = []
        for new in written:
            target = p.track(new.name)
            if target is None:
                target = Track(name=new.name, instrument=new.instrument,
                               volume=new.volume, pan=new.pan)
                p.tracks.append(target)
                report.append(f"новая дорожка «{new.name}» ({new.instrument})")
            elif new.instrument != "рояль" and new.instrument != target.instrument:
                target.instrument = new.instrument
            if mode == "replace":
                _cut(target, lo, hi if span else float("inf"))
            target.notes += new.notes
            report.append(f"{new.name}: {len(new.notes)} нот, такты "
                          f"{p.bar_of(min(n.start for n in new.notes))}–"
                          f"{p.bar_of(max(n.end for n in new.notes) - 1e-6)}")
        if scratch.tempo != p.tempo and "Q:" in abc:
            p.tempo = scratch.tempo
        self._save(p, stamp)
        return "записано: " + "; ".join(report) + "\n\n" + theory.report(p.song())

    @tool("Edit a composition. Actions include transpose (semitones), invert (pivot note), "
          "retrograde, stretch, dynamics, copy, clear, volume, pan, mute, unmute, rename, "
          "instrument, tempo, key and meter. Limit changes to requested tracks and bars.", side_effects=True)
    def music_change(self, piece: str, action: str, value: str = "",
                     track: str = "", bars: str = "") -> str:
        p = self._load(piece)
        stamp = p.updated
        span = _bars(bars, p)
        lo, hi = _span(p, span)
        targets = [t for t in p.tracks if not track or t.name.lower() == track.strip().lower()]
        if track and not targets:
            raise ValueError(f"нет дорожки «{track}»; есть: {', '.join(t.name for t in p.tracks)}")
        inside = [(t, n) for t in targets for n in t.notes
                  if n.start >= lo - 1e-6 and n.start < hi - 1e-6]
        action = action.strip().lower()
        if action == "transpose":
            shift = int(value)
            for t, n in inside:
                if t.instrument != DRUMS:
                    n.pitch = max(0, min(127, n.pitch + shift))
        elif action == "invert":
            axis = theory.parse_pitch(value) if value else 60
            for t, n in inside:
                if t.instrument != DRUMS:
                    n.pitch = max(0, min(127, 2 * axis - n.pitch))
        elif action == "retrograde":
            end = min(hi, max((x.end for _t, x in inside), default=lo))
            for _t, n in inside:
                n.start = lo + (end - n.end)
        elif action == "stretch":
            k = float(value)
            if not 0.125 <= k <= 8:
                raise ValueError("stretch — от 0.125 до 8")
            for _t, n in inside:
                n.start = lo + (n.start - lo) * k
                n.dur *= k
        elif action == "dynamics":
            if value in notation.DYNAMICS:
                for _t, n in inside:
                    n.vel = notation.DYNAMICS[value]
            else:
                k = float(value)
                for _t, n in inside:
                    n.vel = max(1, min(127, round(n.vel * k)))
        elif action == "copy":
            if not span:
                raise ValueError("copy: укажи bars — что копировать")
            dest = (int(value) - 1) * p.bar_len
            for t, n in inside:
                t.notes.append(Note(n.pitch, dest + n.start - lo, n.dur, n.vel))
        elif action == "clear":
            for t in targets:
                _cut(t, lo, hi)
        elif action in ("instrument", "volume", "pan", "mute", "unmute", "rename"):
            for t in targets:
                if action == "instrument":
                    if value not in INSTRUMENTS:
                        raise ValueError(f"нет тембра «{value}»; есть: {', '.join(INSTRUMENTS)}")
                    t.instrument = value
                elif action == "volume":
                    t.volume = max(0.0, min(1.0, float(value)))
                elif action == "pan":
                    t.pan = max(-1.0, min(1.0, float(value)))
                elif action == "rename":
                    t.name = value.strip()[:40] or t.name
                else:
                    t.mute = action == "mute"
        elif action == "sample":

            path, _, root = value.partition("@")
            self.library.resolve(path.strip())
            from .piece import SAMPLER
            for t in targets:
                t.instrument, t.sample = SAMPLER, path.strip()
                t.root = theory.parse_pitch(root) if root.strip() else 60
        elif action == "delete_track":
            if not track:
                raise ValueError("delete_track: какую дорожку?")
            p.tracks = [t for t in p.tracks if t not in targets]
        elif action == "tempo":
            p.tempo = max(20.0, min(300.0, float(value)))
        elif action == "key":
            p.key = theory.key_name(*theory.parse_key(value))
        elif action == "meter":
            num, _, den = value.partition("/")
            p.meter = (int(num), int(den or 4))
        elif action == "title":
            p.title = value.strip()[:80] or p.title
        elif action == "idea":
            p.notes_text = value.strip()
        else:
            raise ValueError(f"не знаю действия «{action}»")
        self._save(p, stamp)
        return f"{action}: готово\n" + theory.report(p.song())

    @tool("Analyze the composition's harmony, arrangement and note patterns.")
    def music_analyze(self, piece: str = "") -> str:
        p = self._load(piece)
        rows = theory.harmony(p.song())
        detail = " | ".join(f"{r['bar']}.{r['beat']:g} {r['chord']} шерох. {r['rough']}"
                            for r in rows[:64])
        curve = theory.tension(p.song())
        parts = " ".join(f"{c['bar']}:{c['value']}(пл{c['density']} гр{c['loud']} "
                         f"ш{c['rough']} уд{c['far']})" for c in curve[:48])
        return f"{theory.report(p.song())}\n\nпо полутактам: {detail}\n\nнапряжение подробно: {parts}"

    @tool("Identify a chord from the supplied notes in the given key.")
    def music_chord(self, notes: str, key: str = "C") -> str:
        pitches = [theory.parse_pitch(x) for x in re.split(r"[\s,]+", notes.strip()) if x]
        chord = theory.name_chord(pitches)
        if chord is None:
            raise ValueError("дай звуки: «C4 E4 G4»")
        lines = [f"{chord['symbol']} — {chord['title']}"]
        if chord["quality"] != "?":
            lines.append(f"ступень в {key}: {theory.roman(chord, key)}")
        bass = min(pitches)
        lines.append("от баса: " + ", ".join(
            f"{theory.pitch_name(p)} — {theory.interval_name(bass, p)}"
            for p in sorted(pitches) if p != bass))
        lines.append(f"шероховатость: {theory.roughness(sorted(set(pitches)))} "
                     f"(для сравнения: C4–G4 {theory.roughness([60, 67])}, "
                     f"C4–C#4 {theory.roughness([60, 61])})")
        return "\n".join(lines)

    @tool("Render and analyze a piece by bar. Inspect levels, brightness and prominent pitches "
          "against the score. Leave engine empty for the studio default. Send only if requested.",
          side_effects=True)
    def music_listen(self, piece: str = "", send: bool = False, engine: str = "") -> str:
        p = self._load(piece)
        files = self.render_files(p, engine)
        heard = hearing.words(hearing.listen(files["piece"], files["audio"], files["rate"]))
        tail = ""
        if send:
            target = files["mp3"] or files["wav"]
            tail = "\n" + self._send(target, p.title)
        return f"«{p.title}» сыграна ({files['engine']})\n{heard}{tail}"

    @tool("Export a piece as a MIDI file or import a file from path into a new piece. Use send "
          "only on request.", side_effects=True)
    def music_midi(self, action: str, piece: str = "", path: str = "",
                   send: bool = False) -> str:
        if action == "export":
            p = self._load(piece)
            out = midi.write(p.song(), music_path(self.home, f"export/{p.id}.mid"))
            return f"MIDI: {out}" + ("\n" + self._send(out) if send else "")
        if action == "import":
            src = Path(path).expanduser()
            if not src.is_file():
                raise ValueError(f"нет файла {src}")
            title = piece or src.stem
            p = midi.read(src, self.shelf.new_id(title), title)
            p.author = "хозяин"
            p.split_patterns(4)
            self._save(p, expect=0)
            return f"импортировано «{p.title}» [{p.id}]\n" + theory.report(p.song())
        raise ValueError("action: export или import")

    @tool("Inspect and edit a track synth. Actions include list, show, preset by name and set with "
          "a knob ID and value.",
          side_effects=True)
    def music_patch(self, action: str, piece: str = "", track: str = "",
                    knob: str = "", value: str = "") -> str:
        from . import patch as patch_mod
        from .piece import SYNTH
        action = action.strip().lower()
        if action == "list":
            return "пресеты: " + ", ".join(self.presets.names()) + "\nтаблицы: " + "; ".join(
                f"{k} — {v}" for k, v in patch_mod.TABLES.items())
        if action == "knobs":
            return "ручки: " + ", ".join(patch_mod.knobs()) + "\nцели LFO: " + ", ".join(
                patch_mod.TARGETS) + "; фильтры: " + ", ".join(patch_mod.FILTERS)
        p = self._load(piece)
        stamp = p.updated
        t = p.track(track) if track else (p.tracks[0] if p.tracks else None)
        if t is None and track.strip() and action in ("preset", "set"):

            t = Track(name=track.strip()[:40], instrument=SYNTH)
            p.tracks.append(t)
        if t is None:
            raise ValueError(f"нет дорожки «{track}»; есть: {', '.join(x.name for x in p.tracks)}")
        current = t.patch or patch_mod.DEFAULT
        if action == "show":
            return patch_mod.describe(current) if t.instrument == SYNTH else \
                f"«{t.name}» играет тембром «{t.instrument}», не синтом"
        if action == "preset":
            t.patch = self.presets.get(value)
        elif action == "set":
            t.patch = patch_mod.set_value(current, knob, value)
        elif action == "save":
            named = dict(current, name=value.strip() or current.get("name") or t.name)
            return f"пресет сохранён: {self.presets.save(named)}"
        else:
            raise ValueError("action: list, knobs, show, preset, set, save")
        t.instrument = SYNTH
        self._save(p, stamp)
        return f"«{t.name}»: {patch_mod.describe(t.patch)}"

    @tool("Browse available samples by folder before placing clips.")
    def music_samples(self, folder: str = "") -> str:
        items = [x for x in self.library.tree()
                 if not folder or x["folder"].lower().startswith(folder.lower())]
        if not items:
            return "сэмплов нет" + (f" в «{folder}»" if folder else "")
        return "\n".join(f"{x['path']} ({x['kb']} КБ)" for x in items[:200])

    @tool("Edit playlist clips and automation. Use list before add, pattern, remove, loop, split "
          "or automate. Select bar and lane, use gain 0–2 and beats 0 for full audio. Use "
          "parameter IDs from music_instrument show.", side_effects=True)
    def music_clip(self, action: str, piece: str = "", path: str = "", bar: int = 1,
                   lane: int = 0, beats: float = 0, gain: float = 1.0, index: int = 0,
                   bars: str = "", track: str = "", control: str = "", points: str = "") -> str:
        p = self._load(piece)
        stamp = p.updated
        if action == "list":
            if not p.clips:
                return "клипов нет" + (f"; луп {p.loop[0]}–{p.loop[1]}" if p.loop else "")
            rows = []
            for i, c in enumerate(p.clips, start=1):
                label = c.get("path") or c.get("auto", {}).get("target")
                if "pattern" in c:
                    pat = p.pattern(c["pattern"]) or {}
                    label = f"паттерн {c['pattern']} «{pat.get('name') or 'без имени'}»"
                rows.append(f"{i}: {label or 'клип'} с такта {p.bar_of(c.get('start', 0))}, "
                            f"дорожка {c.get('lane', 0)}")
            return "\n".join(rows)
        if action == "add":
            self.library.resolve(path)
            p.clips.append({"path": path, "start": (max(1, bar) - 1) * p.bar_len,
                            "lane": max(0, lane), "beats": max(0.0, beats),
                            "gain": max(0.0, min(2.0, gain))})
        elif action == "pattern":
            if p.pattern(index) is None:
                raise ValueError(f"паттерна {index} нет")
            p.clips.append({"pattern": index, "start": (max(1, bar) - 1) * p.bar_len,
                            "lane": max(0, lane)})
        elif action == "automate":
            t = p.track(track) if track else None
            if t is None or t.instrument != "элизиум":
                raise ValueError("укажи дорожку со встроенным инструментом")
            iid = self.ely.find(str(t.ely.get("id") or ""))
            spec = next((s for s in self.ely.meta(iid)["params"] if s["id"] == control), None)
            if not spec or spec["menu"] or spec["max"] <= spec["min"]:
                raise ValueError(f"ручка «{control}» не поддерживает непрерывную автоматизацию")
            length = beats if beats > 0 else p.bar_len
            if not math.isfinite(length):
                raise ValueError("укажи конечную длину клипа")
            curve = _automation_points(points, length)
            target = f"ely:{p.tracks.index(t)}:{iid}:{control}"
            p.clips.append({"start": (max(1, bar) - 1) * p.bar_len, "lane": max(0, lane),
                            "beats": length, "auto": {"target": target, "points": curve}})
        elif action == "remove":
            if not 1 <= index <= len(p.clips):
                raise ValueError(f"клипа {index} нет")
            p.clips.pop(index - 1)
        elif action == "loop":
            span = _bars(bars, p)
            p.loop = list(span) if span else None
        elif action == "split":
            made = p.split_patterns(max(1, int(beats or 4)))
            self._save(p, stamp)
            return f"ноты каналов разложены в {made} паттернов по {int(beats or 4)} такта"
        else:
            raise ValueError("action: add, list, pattern, automate, remove, loop, split")
        self._save(p, stamp)
        return f"{action}: готово; клипов {len(p.clips)}" + (
            f"; луп {p.loop[0]}–{p.loop[1]}" if p.loop else "")

    @tool("Manage VST instruments. Use list to discover plugins, use to assign a plugin, params to "
          "find controls by query and set to change values. Render to verify.", side_effects=True)
    def music_vst(self, action: str, piece: str = "", track: str = "", plugin: str = "",
                  query: str = "", values: str = "") -> str:
        action = action.strip().lower()
        if action == "list":
            found = self.vst.plugins()
            return ("VST: " + ", ".join(found)) if found else "VST-плагинов нет"
        p = self._load(piece)
        stamp = p.updated
        t = p.track(track) if track else None
        if action == "use":
            name, _path = self.vst.find(plugin)
            if t is None:
                t = Track(name=(track or name).strip()[:40], instrument=VST)
                p.tracks.append(t)
            t.instrument, t.vst = VST, {"plugin": name, "params": {}}
            self._save(p, stamp)
            return f"«{t.name}» играет {name}"
        if t is None or t.instrument != VST:
            raise ValueError("укажи дорожку с VST (music_vst use)")
        if action == "params":
            got = self.vst.params(p, t, query)
            return f"{t.vst.get('plugin')}: {got['total']} параметров\n" + "\n".join(
                f"{x['index']}: {x['name']} = {x['value']} ({x['text']})" for x in got["params"])
        if action == "set":
            pairs = {}
            for chunk in re.split(r"[;\n]+", values):
                if "=" in chunk:
                    key, _, val = chunk.partition("=")
                    pairs[key.strip()] = float(val)
            if not pairs:
                raise ValueError("values: «Имя=0.4; Другое=0.7»")
            got = self.vst.set(p, t, pairs)
            p.updated = time.time()
            self._save(p, stamp)
            return "\n".join(f"{x.get('param')}: " + (f"{x['value']:.3f}" if "value" in x
                                                       else x.get("error", "")) for x in got["done"])
        raise ValueError("action: list, use, params, set")

    @tool("Manage built-in Euterpe instruments. Use list, use, show, set, presets, preset or save. "
          "Read parameter IDs and ranges with show before setting values. Render the result to "
          "check the sound.", side_effects=True)
    def music_instrument(self, action: str, piece: str = "", track: str = "",
                         instrument: str = "", preset: str = "", values: str = "",
                         name: str = "") -> str:
        from .forge_bank import ForgeBank, for_plugin
        from .piece import ELY

        bank = for_plugin(self)
        action = action.strip().lower()
        if action == "list":
            return "\n".join(f"{c['name']} ({c['id']}) — {c.get('kind', '')}: "
                             f"{c.get('description', c.get('error', ''))}; пресетов "
                             f"{len(c.get('presets', []))}" for c in bank.catalog())
        if action == "presets" and instrument and not track:
            iid = bank.find(instrument)
            return bank.presets_text(iid, preset)
        p = self._load(piece)
        stamp = p.updated
        t = p.track(track) if track else None
        if action == "use":
            iid = bank.find(instrument)
            if t is None:
                t = Track(name=(track or bank.meta(iid)["name"]).strip()[:40], instrument=ELY)
                p.tracks.append(t)
            t.instrument, t.ely = ELY, {"id": iid, "params": {}, "preset": ""}
            msg = f"«{t.name}» играет {bank.meta(iid)['name']}"
            if preset:
                key, params = bank.preset(iid, preset)
                t.ely.update(params=params, preset=key)
                msg += f", пресет «{key}»"
            self._save(p, stamp)
            return msg
        if t is None or t.instrument != ELY:
            raise ValueError("укажи дорожку со своим инструментом (music_instrument use)")
        iid = bank.find(t.ely.get("id", ""))
        if action == "show":
            head = f"«{t.name}», пресет: {t.ely.get('preset') or '—'}\n"
            if isinstance(bank, ForgeBank):
                return head + bank.describe(iid, t.ely.get("params"), values.strip())
            return head + bank.describe(iid, t.ely.get("params"))
        if action == "presets":
            return bank.presets_text(iid, preset)
        if action == "preset":
            key, params = bank.preset(iid, preset)
            t.ely = {**t.ely, "params": params, "preset": key}
            self._save(p, stamp)
            return f"«{t.name}»: пресет «{key}»"
        if action == "set":
            pairs = {}
            for chunk in re.split(r"[;\n]+", values):
                if "=" in chunk:
                    key, _, val = chunk.partition("=")
                    pairs[key.strip()] = val.strip()
            if not pairs:
                raise ValueError("values: «f_cut=800; Резонанс=0.6»")
            params, done = bank.apply(iid, t.ely.get("params") or {}, pairs)
            t.ely = {**t.ely, "params": params, "preset": ""}
            self._save(p, stamp)
            return f"«{t.name}»:\n" + "\n".join(done)
        if action == "save":
            params = t.ely.get("params") or {}
            if not params or not isinstance(bank, ForgeBank):
                params = {**bank.defaults(iid), **params}
            saved = bank.save_preset(iid, name or preset, params)
            return f"пресет «{saved}» сохранён у {bank.meta(iid)['name']}"
        raise ValueError("action: list, use, show, set, presets, preset, save")

    @tool("Inspect composition history or retrieve a specific version.", side_effects=True)
    def music_history(self, piece: str = "", version: int = 0) -> str:
        p = self._load(piece)
        versions = self.shelf.versions(p.id)
        if not version:
            if not versions:
                return "прошлых версий нет"
            return "\n".join(f"{i}: {v.stem.split('.', 1)[1]}" for i, v in
                             enumerate(versions[:20], start=1))
        if not 1 <= version <= len(versions):
            raise ValueError(f"версии {version} нет (есть 1–{len(versions)})")
        old = self.shelf.read_version(p, versions[version - 1])
        self._save(old, expect=p.updated)
        return f"возвращена версия {version}\n" + theory.report(old)

def _automation_points(points: str, length: float) -> list[tuple[float, float]]:
    parts = [s for s in points.split(";") if s.strip()]
    if not 1 <= len(parts) <= 64:
        raise ValueError("нужна от 1 до 64 точек в виде «0=0.2; 4=0.8»")
    curve = {}
    for part in parts:
        try:
            pos, value = map(float, part.split("=", 1))
        except ValueError as fault:
            raise ValueError(f"точка «{part.strip()}» должна быть в виде «доля=значение»") from fault
        if not 0 <= pos <= length or not 0 <= value <= 1:
            raise ValueError("точка должна лежать внутри клипа, значение — от 0 до 1")
        curve[pos] = value
    return sorted(curve.items())

def _with_header(abc: str, piece: Piece) -> str:

    text = abc.strip()
    has = {m.group(1) for m in re.finditer(r"(?m)^([A-Z]):", text)}
    head = []
    if "M" not in has:
        head.append(f"M:{piece.meter[0]}/{piece.meter[1]}")
    if "L" not in has:
        head.append("L:1/8")
    if "K" not in has:
        head.append(f"K:{piece.key}")
    return "\n".join(head + [text])
