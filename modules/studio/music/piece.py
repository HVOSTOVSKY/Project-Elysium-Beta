"""Represent a composition with tracks, notes, tempo, time signature and key."""
from __future__ import annotations

import builtins
import json
import math
import os
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ely.core.music_root import music_root
from ely.core.studio_store import atomic_write, next_revision, revision, write_guard

INSTRUMENTS = {
    "рояль": 0, "челеста": 8, "орган": 19, "гитара": 24, "бас": 33,
    "струнные": 48, "скрипка": 40, "виолончель": 42, "хор": 52,
    "труба": 56, "валторна": 60, "флейта": 73, "кларнет": 71, "гобой": 68,
    "арфа": 46, "пэд": 89, "щипок": 45, "ударные": -1,

    "синт": 81, "сэмплер": 0, "vst": 0,

    "элизиум": 81,
}
SYNTH, SAMPLER, VST, ELY = "синт", "сэмплер", "vst", "элизиум"
OWN = (SYNTH, SAMPLER, VST, ELY)
DRUMS = "ударные"

@dataclass
class Note:
    pitch: int
    start: float
    dur: float
    vel: int = 80

    @property
    def end(self) -> float:
        return self.start + self.dur

def _freeze_reference(value: object) -> dict | None:
    """Keep the cache key, never the location of a previous profile."""
    if not isinstance(value, dict):
        return None
    path, beats = value.get("path"), value.get("beats")
    if not isinstance(path, str) or "\0" in path:
        return None
    if isinstance(beats, bool) or not isinstance(beats, (int, float)):
        return None
    try:
        if beats <= 0 or not math.isfinite(beats):
            return None
    except OverflowError:
        return None
    path = path.replace("\\", "/")
    directory, _, name = path.rpartition("/")
    if any(part in (".", "..") for part in path.split("/")):
        return None
    if directory != "cache/freeze" and not (
        re.match(r"^(?:[A-Za-z]:)?/", directory) and directory.endswith("/cache/freeze")
    ):
        return None
    if not re.fullmatch(r"(?:[^\W_]|-)*-ch[0-9]+-[0-9]+\.wav", name):
        return None
    return {"path": f"cache/freeze/{name}", "beats": beats}


@dataclass
class Track:
    name: str
    instrument: str = "рояль"
    notes: list[Note] = field(default_factory=list)
    volume: float = 0.8
    pan: float = 0.0
    mute: bool = False
    patch: dict | None = None
    sample: str = ""
    root: int = 60
    color: str = ""
    fx: dict = field(default_factory=dict)
    vst: dict = field(default_factory=dict)
    ely: dict = field(default_factory=dict)

    insert: int = 0
    cut: int = 0
    cut_by: int = 0
    group: str = ""
    sampler: dict = field(default_factory=dict)
    frozen: dict | None = None

    def sorted(self) -> list[Note]:
        return sorted(self.notes, key=lambda n: (n.start, n.pitch))

@dataclass
class Piece:
    id: str
    title: str
    tempo: float = 96.0
    meter: tuple[int, int] = (4, 4)
    key: str = "C"
    tracks: list[Track] = field(default_factory=list)
    notes_text: str = ""
    author: str = "Элиза"

    clips: list[dict] = field(default_factory=list)
    loop: list[int] | None = None

    patterns: list[dict] = field(default_factory=list)

    mixer: dict = field(default_factory=dict)
    playlist: dict = field(default_factory=dict)
    rack: dict = field(default_factory=dict)
    created: float = field(default_factory=time.time)
    updated: float = field(default_factory=time.time)
    key_lock: bool | None = None

    @property
    def bar_len(self) -> float:
        """Return bar length in quarter notes, e.g. 3 for 3/4 or 6/8 and 4 for 2/2."""
        num, den = self.meter
        return num * 4.0 / den

    def pattern(self, pid) -> dict | None:
        return next((x for x in self.patterns if str(x.get("id")) == str(pid)), None)

    def pattern_len(self, pat: dict | None) -> float:

        if not pat:
            return self.bar_len
        end = max((float(n.get("start", 0)) + float(n.get("dur", 0))
                   for n in pat.get("notes") or []), default=0.0)
        return max(float(pat.get("beats") or 0), -(-(end - 1e-9) // self.bar_len) * self.bar_len,
                   self.bar_len)

    def clip_beats(self, clip: dict) -> float:
        if "pattern" in clip:
            return float(clip.get("beats") or self.pattern_len(self.pattern(clip["pattern"])))
        return float(clip.get("beats") or 0)

    def song(self) -> Piece:

        lanes = (self.playlist or {}).get("tracks") or []
        muted = {i for i, t in enumerate(lanes) if isinstance(t, dict) and t.get("mute")}
        placed = [c for c in self.clips if "pattern" in c and not c.get("mute")
                  and int(c.get("lane", 0)) not in muted]
        if not placed and not any("auto" in c for c in self.clips):
            return self
        song = Piece.from_json(self.to_json())
        song.clips = [c for c in self.clips if "pattern" not in c and "auto" not in c]
        song.patterns = []
        for clip in placed:
            pat = self.pattern(clip["pattern"])
            if not pat:
                continue
            start, length = float(clip.get("start") or 0), self.clip_beats(clip)

            offset = float(clip.get("offset") or 0)
            for n in pat.get("notes") or []:
                if n.get("mute"):
                    continue
                i = int(n.get("track", 0))
                at = float(n["start"]) - offset
                if not 0 <= i < len(song.tracks) or not -1e-9 <= at < length - 1e-9:
                    continue
                song.tracks[i].notes.append(Note(
                    pitch=int(n["pitch"]), start=start + at,
                    dur=float(n["dur"]), vel=int(n.get("vel", 90))))
        return song

    def split_patterns(self, bars: int = 4) -> int:

        span = max(1, bars) * self.bar_len
        lane = max((int(c.get("lane", 0)) + 1 for c in self.clips), default=0)
        next_id = max((int(x.get("id", 0)) for x in self.patterns), default=0) + 1
        made = 0
        for i, track in enumerate(self.tracks):
            if not track.notes:
                continue
            seen: dict[tuple, int] = {}
            letters = 0
            segments: dict[int, list[Note]] = {}
            for n in track.notes:
                segments.setdefault(int(n.start // span + 1e-9), []).append(n)
            for k in sorted(segments):
                base = k * span
                rel = sorted((round(n.start - base, 4), n.pitch, round(n.dur, 4), n.vel)
                             for n in segments[k])
                key = tuple(rel)
                pid = seen.get(key)
                if pid is None:
                    pid = seen[key] = next_id
                    next_id += 1
                    name = f"{track.name} {chr(ord('A') + letters % 26)}"
                    letters += 1
                    self.patterns.append({
                        "id": pid, "name": name[:40], "beats": span, "color": track.color,
                        "notes": [{"track": i, "start": s, "pitch": pt, "dur": d, "vel": v}
                                  for s, pt, d, v in rel]})
                    made += 1
                self.clips.append({"pattern": pid, "start": base, "lane": lane})
            track.notes = []
            lane += 1
        return made

    def to_fl(self) -> int:

        bar = self.bar_len
        mixer = dict(self.mixer or {})
        inserts = list(mixer.get("inserts") or [])

        arranged = bool(self.patterns)
        for t in self.tracks:
            if t.insert > len(inserts) or (not arranged and t.insert <= 0):
                inserts.append({"name": t.name[:40], "vol": 0.8, "pan": 0.0, "fx": []})
                t.insert = len(inserts)
        mixer["inserts"] = inserts
        self.mixer = mixer
        lanes = list((self.playlist or {}).get("tracks") or [])
        next_id = max((int(x.get("id", 0)) for x in self.patterns), default=0) + 1

        def busy(lane: int, a: float, b: float) -> bool:
            for c in self.clips:
                if int(c.get("lane", 0)) != lane:
                    continue
                s0 = float(c.get("start") or 0)
                if s0 < b and a < s0 + self.clip_beats(c):
                    return True
            return False

        made = 0
        for i, t in enumerate(self.tracks):
            if not t.notes:
                continue
            base = int(min(n.start for n in t.notes) // bar) * bar
            end = max(n.end for n in t.notes)
            beats = max(bar, -(-(end - base) // bar) * bar)
            pid = next_id
            next_id += 1
            self.patterns.append({
                "id": pid, "name": t.name[:40], "beats": beats, "color": t.color,
                "notes": [{"track": i, "pitch": n.pitch, "start": round(n.start - base, 6),
                           "dur": n.dur, "vel": n.vel} for n in t.sorted()]})
            lane = i
            while busy(lane, base, base + beats):
                lane += 1
            self.clips.append({"pattern": pid, "start": base, "lane": lane})
            while len(lanes) <= lane:
                lanes.append({})
            if not lanes[lane].get("name"):
                lanes[lane] = {**lanes[lane], "name": t.name[:40]}
            t.notes = []
            made += 1
        self.playlist = {**(self.playlist or {}), "tracks": lanes}
        return made

    def bars(self) -> int:
        end = max((n.end for t in self.tracks for n in t.notes), default=0.0)
        end = max([end, *(float(c.get("start", 0)) + self.clip_beats(c)
                          for c in self.clips)])
        return max(1, int(-(-end // self.bar_len)))

    def bar_of(self, beat: float) -> int:
        """Return a one-based bar number."""
        return int(beat // self.bar_len) + 1

    def seconds(self, beats: float) -> float:
        return beats * 60.0 / self.tempo

    def track(self, name: str) -> Track | None:
        low = name.strip().lower()
        for t in self.tracks:
            if t.name.lower() == low:
                return t
        return None

    def to_json(self) -> dict:
        data = asdict(self)
        data["meter"] = list(self.meter)
        if not isinstance(self.key_lock, bool):
            del data["key_lock"]
        for track in data["tracks"]:
            frozen = _freeze_reference(track.pop("frozen"))
            if frozen is not None:
                track["frozen"] = frozen
        return data

    @classmethod
    def from_json(cls, data: dict) -> Piece:
        from .midi import fix_name

        if not isinstance(data, dict):
            raise ValueError("это не пьеса")
        tracks = [Track(name=fix_name(t["name"]), instrument=t.get("instrument", "рояль"),
                        notes=[Note(**{k: n[k] for k in ("pitch", "start", "dur", "vel")
                                       if k in n}) for n in t.get("notes", [])],
                        volume=float(t.get("volume", 0.8)),
                        pan=float(t.get("pan", 0.0)), mute=bool(t.get("mute")),
                        patch=t.get("patch") or None, sample=str(t.get("sample") or ""),
                        root=int(t.get("root", 60)), color=str(t.get("color") or ""),
                        fx=dict(t.get("fx") or {}), vst=dict(t.get("vst") or {}),
                        ely=dict(t.get("ely") or {}), insert=int(t.get("insert") or 0),
                        cut=int(t.get("cut") or 0), cut_by=int(t.get("cut_by") or 0),
                        group=str(t.get("group") or ""), sampler=dict(t.get("sampler") or {}),
                        frozen=_freeze_reference(t.get("frozen")))
                  for t in data.get("tracks", [])]
        meter = data.get("meter") or [4, 4]
        return cls(id=data["id"], title=data.get("title", data["id"]),
                   tempo=float(data.get("tempo", 96)),
                   meter=(int(meter[0]), int(meter[1])),
                   key=data.get("key", "C"), tracks=tracks,
                   key_lock=data.get("key_lock") if isinstance(data.get("key_lock"), bool) else None,
                   notes_text=data.get("notes_text", ""),
                   author=data.get("author", "Элиза"),
                   clips=[dict(c) for c in data.get("clips") or [] if isinstance(c, dict)],
                   loop=list(data["loop"])[:2] if data.get("loop") else None,
                   patterns=[dict(x) for x in data.get("patterns") or [] if isinstance(x, dict)],
                   mixer=dict(data.get("mixer") or {}), playlist=dict(data.get("playlist") or {}),
                   rack=dict(data.get("rack") or {}),
                   created=float(data.get("created", time.time())),
                   updated=float(data.get("updated", time.time())))

def slug(title: str) -> str:
    """Keep Latin and Cyrillic letters and digits in filenames and replace other characters with hyphens."""
    base = re.sub(r"[^0-9A-Za-zА-Яа-яЁё]+", "-", title.strip().lower()).strip("-")
    return (base or "пьеса")[:48]

class ProjectMismatch(ValueError):
    """A stale edit cannot be retried against a different score."""


class Shelf:
    _id = re.compile(r"[0-9A-Za-zА-Яа-яЁё-]{1,64}")

    def __init__(self, home: Path):
        self._folder = Path(home) / "music"
        self.dir = music_root(self._folder)
        self.history = self.dir / "history"

    def path(self, piece_id: str) -> Path:
        if not self._id.fullmatch(piece_id or ""):
            raise ValueError(f"нет такой пьесы: {piece_id!r}")
        path = self.dir / f"{piece_id}.json"
        if path.is_symlink():
            raise ValueError("Ссылка вместо файла пьесы")
        return path

    def list(self) -> list[Piece]:
        if not self.dir.exists():
            return []
        out = []
        for path in self.dir.glob("*.json"):
            try:
                out.append(self.load(path.stem))
            except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, OverflowError):
                continue
        return sorted(out, key=lambda p: -p.updated)

    def load(self, piece_id: str) -> Piece:
        path = self.path(piece_id)
        if not path.is_file():
            raise ProjectMismatch(f"нет такой пьесы: {piece_id}")
        try:
            data = json.loads(path.read_text("utf-8"))
        except FileNotFoundError as fault:
            raise ProjectMismatch(f"нет такой пьесы: {piece_id}") from fault
        if not isinstance(data, dict) or data.get("id") != piece_id:
            raise ProjectMismatch("Файл принадлежит другой пьесе")
        return Piece.from_json(data)

    def find(self, name: str) -> Piece:
        # Only a missing id can fall back to a title search.
        if self._id.fullmatch(name or "") and self.path(name).exists():
            return self.load(name)
        low = name.strip().lower()
        pieces = self.list()
        for piece in pieces:
            if low and (piece.title.lower() == low or piece.id.lower() == low):
                return piece
        for piece in pieces:
            if low and low in piece.title.lower():
                return piece
        raise ValueError(f"нет такой пьесы: {name}")

    def _reserved(self) -> set[str]:
        """Archived revisions and recovery journals share the live score's namespace."""
        names: set[str] = set()
        for directory in (self.history, self.dir / "trash", self.dir / "pending"):
            if directory.is_symlink():
                raise ValueError("Ссылка вместо каталога версий пьесы")
            try:
                with os.scandir(directory) as entries:
                    names.update(e.name.partition(".")[0] for e in entries if e.name.endswith(".json"))
            except FileNotFoundError:
                continue
        return names

    def new_id(self, title: str) -> str:
        base = slug(title)
        reserved = self._reserved()
        candidate, n = base, 2
        while candidate in reserved or (self.dir / f"{candidate}.json").exists():
            candidate, n = f"{base}-{n}", n + 1
        return candidate

    def discard(self, piece_id: str) -> None:
        if self.dir != music_root(self._folder):
            raise ValueError("Music library path changed")
        with write_guard(self.dir):
            self.load(piece_id)
            trash = self.dir / "trash"
            if trash.is_symlink():
                raise ValueError("Ссылка вместо корзины пьес")
            trash.mkdir(exist_ok=True)
            dest = trash / f"{piece_id}.{time.time_ns()}.json"
            if dest.exists() or dest.is_symlink():
                raise ValueError("Такая копия уже есть в корзине")
            self.path(piece_id).rename(dest)

    def save(self, piece: Piece, expect: float | None = None) -> Piece:
        """Save against the expected revision, skipping the check when expect is None."""
        if self.dir != music_root(self._folder):
            raise ValueError("Music library path changed")
        with write_guard(self.dir):
            path = self.path(piece.id)
            previous = path.read_text("utf-8") if path.exists() else None
            old = json.loads(previous) if previous is not None else {}
            if not isinstance(old, dict) or (previous is not None and old.get("id") != piece.id):
                raise ValueError("Повреждён файл пьесы")
            at = revision(old.get("updated", 0))
            if previous is not None and expect == 0 and at > 0:
                raise ConflictError(at)
            if "created" in old:
                created = revision(old["created"])
                if abs(created - revision(piece.created)) > 1e-6:
                    raise ProjectMismatch("Черновик относится к другой пьесе")
                piece.created = created
            if expect is not None and abs(at - revision(expect)) > 1e-6:
                raise ConflictError(at)
            if previous is None and piece.id in self._reserved():
                raise ProjectMismatch("Идентификатор занят архивом или черновиком")
            updated = next_revision(at)
            raw = json.dumps(dict(piece.to_json(), updated=updated), ensure_ascii=False,
                             indent=1, allow_nan=False)
            if previous is not None:
                seconds, millis = divmod(round(at * 1000), 1000)
                stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(seconds))
                stamp += f"-{millis:03d}"
                version = self.history / f"{piece.id}.{stamp}.json"
                if version.exists():
                    version = self.history / f"{piece.id}.{stamp}-{time.time_ns()}.json"
                atomic_write(version, previous)
            atomic_write(path, raw)
            piece.updated = updated
            return piece

    def versions(self, piece_id: str) -> builtins.list[Path]:
        self.path(piece_id)
        if self.history.is_symlink():
            raise ValueError("Ссылка вместо каталога версий пьесы")
        return sorted(self.history.glob(f"{piece_id}.*.json"), reverse=True)

    def read_version(self, current: Piece, path: Path) -> Piece:
        if path.parent != self.history or self.history.is_symlink() or path.is_symlink():
            raise ValueError("Недопустимый путь версии пьесы")
        data = json.loads(path.read_text("utf-8"))
        if not isinstance(data, dict) or data.get("id") != current.id:
            raise ProjectMismatch("Версия относится к другой пьесе")
        data.setdefault("created", current.created)
        return Piece.from_json(data)

class ConflictError(RuntimeError):
    def __init__(self, current: float):
        super().__init__("пьесу успели поменять — перечитай и правь заново")
        self.current = current
