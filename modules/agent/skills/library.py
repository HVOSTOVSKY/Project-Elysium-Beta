"""Parse, cache, deduplicate and update skills while preserving their history."""

from __future__ import annotations

import filecmp
import hashlib
import os
import re
import shutil
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from ely.core.studio_store import atomic_write, write_guard

STAGES = ("draft", "tested", "core")

LINE_BUDGET = 220

INDEX_LINE = 80
NAME_RX = re.compile(r"^[a-z0-9][a-z0-9-]{2,40}$")

TOKENS_ADVICE = 1500

CONTRACT_RX = re.compile(
    r"^(?:use |check |verify |inspect |review |keep |start |read |test |do |never |confirm |identify |"
    r"run |open |separate |write |compare |state |record |report |include |capture |select |define |begin |establish |locate |"
    r"не\s|обязательно\s|всегда\s|провер(?:ь|те|ить)\s|сначал(?:а|о)\s|"
    r"обязат\w*\s|ни\s|только\s|\d+[.)]\s)", re.I)

def contract_of(body: str, limit: int = 6, width: int = 110) -> list[str]:

    out: list[str] = []
    for line in body.splitlines():
        clean = " ".join(line.strip().lstrip("-*• ").split())
        if len(clean) < 12:
            continue
        if CONTRACT_RX.match(clean):
            out.append(clean[:width] + ("…" if len(clean) > width else ""))
        if len(out) >= limit:
            break
    return out

SCAN_TTL = 2.0

FIELD_ORDER = ("name", "description", "stage", "tags", "tools", "requires",
               "author", "source", "created", "updated")
LIST_FIELDS = ("tags", "tools", "requires")

@dataclass
class Skill:
    name: str
    description: str
    stage: str
    path: Path
    tags: list[str] = field(default_factory=list)
    body: str = ""

    tools: list[str] = field(default_factory=list)

    requires: list[str] = field(default_factory=list)

    meta: dict = field(default_factory=dict)

    origin: str = "user"
    revision: str = field(default="", repr=False, compare=False)

    @property
    def short(self) -> str:

        text = " ".join(self.description.split())
        return text[:LINE_BUDGET] + ("…" if len(text) > LINE_BUDGET else "")

    @property
    def trigger(self) -> str:

        text = " ".join(self.description.split())
        found = re.search(r"\bГрузи\w*[,:]?\s*", text, flags=re.I)
        tail = text[found.end():] if found else text
        if len(tail) <= INDEX_LINE:
            return tail.rstrip(".")
        cut = tail[:INDEX_LINE].rsplit(" ", 1)[0].rstrip(",;:—- ")
        return cut + "…"

    @property
    def folder(self) -> Path:
        return self.path.parent

    @property
    def tokens(self) -> int:
        """Estimate token count using 3.5 characters per token for Russian text."""
        return round(len(self.body) / 3.5)

    def files(self, limit: int = 60) -> list[tuple[str, int]]:

        out: list[tuple[str, int]] = []
        for path in sorted(self.folder.rglob("*")):
            if len(out) >= limit:
                break
            rel = path.relative_to(self.folder)
            if (path.is_dir() or path.name == "SKILL.md"
                    or any(part.startswith((".", "_")) or part == "__pycache__"
                           for part in rel.parts)):
                continue
            try:
                out.append((str(rel), path.stat().st_size))
            except OSError:
                continue
        return out

    def sections(self) -> list[str]:
        """List section headings so callers can load individual parts of a skill."""
        return [m.group(2).strip() for m in
                re.finditer(r"^(#{1,4})\s+(.+)$", self.body, flags=re.M)]

    def section(self, wanted: str) -> str:
        """Prefer an exact heading, falling back to the first substring match."""
        lines = self.body.splitlines()
        query = wanted.strip().casefold()
        if not query:
            return ""
        headings = []
        selected = None
        for i, line in enumerate(lines):
            match = re.match(r"^(#{1,6})\s+(.+)$", line)
            if match:
                title = match[2].strip().casefold()
                headings.append((i, len(match[1]), title))
        for i, level, title in headings:
            if query == title:
                selected = i, level
                break
            if selected is None and query in title:
                selected = i, level
        if selected is None:
            return ""
        start, level = selected
        end = next((i for i, depth, _ in headings if i > start and depth <= level), len(lines))
        return "\n".join(lines[start:end]).strip()


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value

def _as_list(value) -> list[str]:
    if isinstance(value, list):
        items = value
    else:
        text = str(value or "").strip()
        if text.startswith("[") and text.endswith("]"):
            text = text[1:-1]
        items = text.split(",")
    return [_unquote(str(item)).strip() for item in items if str(item).strip()]

def split_frontmatter(text: str) -> tuple[dict, str]:

    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text.strip()
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), -1)
    if end < 0:
        return {}, text.strip()
    meta: dict = {}
    key = ""
    mode = ""
    buffer: list[str] = []

    def flush() -> None:
        nonlocal key, mode, buffer
        if key:
            if mode == "list":
                meta[key] = [_unquote(b) for b in buffer if b]
            elif mode == ">":
                meta[key] = " ".join(b.strip() for b in buffer if b.strip())
            elif mode == "|":
                meta[key] = "\n".join(buffer).strip()
        key, mode, buffer = "", "", []

    for raw in lines[1:end]:
        if not raw.strip() or raw.lstrip().startswith("#"):
            if mode == "|":
                buffer.append("")
            continue
        indented = raw[:1] in (" ", "\t")
        stripped = raw.strip()
        if mode and (indented or (mode == "list" and stripped.startswith("- "))):
            buffer.append(stripped[2:].strip() if mode == "list" else raw.strip())
            continue
        flush()
        if ":" not in raw:
            continue
        name, _, value = raw.partition(":")
        name, value = name.strip(), value.strip()
        if value in (">", ">-", "|", "|-"):
            key, mode = name, value[0]
        elif value == "":
            key, mode = name, "list"
        else:
            meta[name] = _unquote(value)
    flush()
    return meta, "\n".join(lines[end + 1:]).strip()

def origin_of(path: Path, root: Path) -> str:
    try:
        first = path.relative_to(root).parts[0]
    except (ValueError, IndexError):
        return "user"
    return {"core": "core", "agent": "agent"}.get(first, "user")

def parse(path: Path, root: Path | None = None) -> Skill | None:
    """Parse SKILL.md or return None if it cannot be read."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    meta, body = split_frontmatter(text)
    name = str(meta.get("name") or path.parent.name).strip()
    stage = str(meta.get("stage") or "draft").strip()
    return Skill(
        name=name,
        description=" ".join(str(meta.get("description") or "").split()),
        stage=stage if stage in STAGES else "draft",
        path=path,
        tags=_as_list(meta.get("tags", "")),
        body=body,
        tools=_as_list(meta.get("tools", "")),
        requires=_as_list(meta.get("requires", "")),
        meta=meta,
        revision=hashlib.sha256(text.encode()).hexdigest(),
        origin=origin_of(path, root) if root else "user")

def render(meta: dict, body: str) -> str:
    """Rebuild SKILL.md with known fields in order followed by any additional fields."""
    lines = ["---"]
    keys = [k for k in FIELD_ORDER if k in meta] + \
        [k for k in meta if k not in FIELD_ORDER]
    for key in keys:
        value = meta[key]
        if key in LIST_FIELDS or isinstance(value, list):
            value = ", ".join(_as_list(value))
        value = " ".join(str(value).split()) if "\n" not in str(value) else value
        if "\n" in str(value):
            lines.append(f"{key}: |")
            lines += [f"  {line}" for line in str(value).splitlines()]
        else:
            lines.append(f"{key}: {value}")
    lines.append("---")
    return "\n".join(lines) + "\n\n" + body.strip() + "\n"

PRIORITY = {"user": 0, "core": 1, "agent": 2}

def _part(value: str) -> str:
    if not value or value in (".", "..") or any(c in value for c in ("/", chr(92), ":", chr(0))):
        raise ValueError("Недопустимое имя в библиотеке навыков")
    return value

def _local(root: Path, path: Path) -> Path:
    if not path.resolve().is_relative_to(root.resolve()) or path.resolve() != root.resolve() / path.relative_to(root):
        raise ValueError("Путь навыка выходит за пределы библиотеки или проходит по ссылке")
    return path

def _archive(root: Path, name: str, source: Path, reason: str) -> Path:
    folder = _local(root, root / ".history" / _part(name))
    folder.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    mark = f"{stamp}-{time.time_ns():020d}"
    dest = folder / f"{mark}-{_part(reason)}.md"
    counter = 0
    while dest.exists() or dest.is_symlink():
        counter += 1
        dest = folder / f"{mark}-{counter:06d}-{reason}.md"
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        staged = Path(tmp) / "version"
        shutil.copy2(source, staged)
        staged.replace(dest)
    return dest

class Library:
    def __init__(self, root: Path, log=None, *, exclude=frozenset()) -> None:
        self.exclude = exclude
        self.root = Path(root)
        self.log = log
        self._lock = threading.RLock()
        self._parsed: dict[Path, tuple[tuple[int, int, int, int], Skill]] = {}
        self._scan_at = 0.0
        self._skills: list[Skill] = []
        self._dupes: dict[str, list[Path]] = {}
        self._told_dupes: set[str] = set()

    def _paths(self) -> list[Path]:
        if not self.root.exists():
            return []
        out = []
        for base, dirs, files in os.walk(self.root):
            dirs[:] = [d for d in dirs if not d.startswith((".", "_"))]
            path = Path(base) / "SKILL.md"
            if "SKILL.md" in files and not path.is_symlink() and path.is_file():
                out.append(path)
        return sorted(out)

    def invalidate(self) -> None:
        with self._lock:
            self._scan_at = 0.0

    def all(self) -> list[Skill]:
        """List unique skills and refresh the cache when file modification times change."""
        with self._lock:
            if self._scan_at and time.monotonic() - self._scan_at < SCAN_TTL:
                return list(self._skills)
            seen: dict[Path, tuple[tuple[int, int, int, int], Skill]] = {}
            for path in self._paths():
                try:
                    stat = path.stat()
                except OSError:
                    continue
                stamp = (stat.st_mtime_ns, stat.st_size, stat.st_ctime_ns, stat.st_ino)
                cached = self._parsed.get(path)
                if cached and cached[0] == stamp:
                    seen[path] = cached
                    continue
                skill = parse(path, self.root)
                if skill is not None and skill.name not in self.exclude:
                    seen[path] = (stamp, skill)
            self._parsed = seen
            by_name: dict[str, list[Skill]] = {}
            for _stamp, skill in seen.values():
                by_name.setdefault(skill.name.lower(), []).append(skill)
            winners, dupes = [], {}
            for name, group in by_name.items():
                group.sort(key=lambda s: (PRIORITY.get(s.origin, 3), str(s.path)))
                winners.append(group[0])
                if len(group) > 1:
                    dupes[name] = [s.path for s in group]
                    if name not in self._told_dupes and self.log is not None:
                        self._told_dupes.add(name)
                        self.log.warning(
                            "навык %s лежит в %d местах, беру %s", name,
                            len(group), group[0].path)
            self._skills = sorted(winners, key=lambda s: str(s.path))
            self._dupes = dupes
            self._scan_at = time.monotonic()
            return list(self._skills)

    def duplicates(self) -> dict[str, list[Path]]:
        self.all()
        return dict(self._dupes)

    def find(self, name: str) -> Skill | None:
        name = name.strip().lower()
        return next((s for s in self.all() if s.name.lower() == name), None)

    def _current(self, skill: Skill) -> None:
        path = _local(self.root, skill.path)
        if path.name != "SKILL.md" or parse(path, self.root) != skill:
            raise ValueError("Навык изменился. Сначала перечитай его.")

    def _backup(self, skill: Skill, reason: str) -> Path:
        self._current(skill)
        return _archive(self.root, skill.name, skill.path, reason)

    def write(self, skill: Skill, *, meta: dict | None = None,
              body: str | None = None, reason: str = "правка") -> Skill:
        """Save a revision before rewriting a skill and preserve all front matter."""
        with self._lock, write_guard(self.root):
            self._backup(skill, reason)
            new_meta = dict(skill.meta)
            new_meta.setdefault("name", skill.name)
            new_meta.update(meta or {})
            text = render(new_meta, skill.body if body is None else body)
            atomic_write(skill.path, text)
            self.invalidate()
        return self.find(skill.name) or skill

    def create(self, name: str, meta: dict, body: str, where: str = "agent") -> Path:
        with self._lock, write_guard(self.root):
            parent = self.root / _part(where) if where else self.root
            path = _local(self.root, parent / _part(name) / "SKILL.md")
            if path.exists():
                raise ValueError(f"Навык «{name}» уже существует")
            atomic_write(path, render({**meta, "name": name}, body))
            self.invalidate()
            return path

    def trash(self, skill: Skill) -> Path | None:
        """Move the entire skill and its attachments to .trash."""
        with self._lock, write_guard(self.root):
            self._current(skill)
            if skill.folder == self.root:
                raise ValueError("Нельзя убрать всю библиотеку")
            target = _local(self.root, self.root / ".trash" / f"{_part(skill.name)}-{time.time_ns()}")
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                skill.folder.rename(target)
            except OSError as error:
                if self.log is not None:
                    self.log.warning("навык %s не убран в корзину: %s",
                                      skill.name, error)
                return None
            self.invalidate()
            return target

    def history(self, name: str) -> list[Path]:
        folder = _local(self.root, self.root / ".history" / _part(name))
        if not folder.is_dir():
            return []
        return sorted((p for p in folder.glob("*.md") if not p.is_symlink() and p.is_file()), reverse=True)

    def rollback(self, name: str, version: str) -> str:
        skill = self.find(name)
        if skill is None:
            return f"нет навыка «{name}»"
        candidates = [p for p in self.history(name) if p.stem.startswith(version)]
        if not candidates:
            return f"у «{name}» нет версии {version}"
        source = next((p for p in candidates if p.stem == version), candidates[0])
        with self._lock, write_guard(self.root):
            self._backup(skill, "до-отката")
            atomic_write(skill.path, source.read_bytes())
            self.invalidate()
        return f"«{name}» возвращён к версии {source.stem}"

PREVIOUS_FILES = {
    "presentation-design/lib/_src/qa.mjs": {
        "904c433856be79cc8d7ca6ab2643827d2ca8ac8842e50b5ac277bfb148d9ba0d",
    },
}


PREVIOUS_BUNDLES = {
    ("presentation-design", "dd699192dd05a17b5ae861f5e15cc6c8ee775a0cd20d7f49b02ab8c078bb8cbc"): {
        "a95fe59de0e1b84ef7c6df8b40088276f633f30391c78f24877d58ddb9be90c6",
    },
    ("presentation-design", "08361d469c452ef0b3ce8423b835b4549ef10140f67c633ed72de079a60f13ed"): {
        "4554702134b7ac49b17549d3c5b48190a0afb2261d3cc2c90bd27748517d0529",
    },
    ("presentation-design", "9868321bdbe01f39fe8889c46714eadb0b9ac18980026c4fecf5e1d7a5d03e17"): {
        "c99580579cffd49ec79183fb20a84e245323de6c9bcfdad20c5c229c75d7ab55",
    },
    ("llama-tuning", "11957a7f63b99664e045348751932828b4252ab18003e9e62f31423d2228481c"): {
        "1bfa5080e05ba9d3ad34af395edcd6dc624986a8b60629f059d4c1927fbd78c5",
    },
    ("llama-tuning", "f8ff96ee09c39895699b2631741ad3bbcfd03d50e272effed3a78fba7f17edf4"): {
        "208874a1b3018f315d0dfa1ac57e9584830ac5178258f9762b185b40de4f9fe1",
    },
    ("llama-tuning", "6c9b8d22e09a357c8eb647361f9443786d6f13acc803b579d52ed15bcd91a429"): {
        "bb14a01ea528910c0c49a3aafc9aded04befb326450bb8c3be45f378c135bf8c",
    },
    ("llama-tuning", "14b2d749e3c4a6794ffe616107ed4be0c7983e84d14f884f28dce0eee1c3d932"): {
        "151b8bbb5bf23ba5178d0e8b979e2bd9e2ce3913e5a541ea91380c87a68b7a52",
    },
    ("python-craft", "de077ac98ffb9aca9db7a199f645675c90c0ebcf7e09c7153d784a084bcd55a8"): {
        "60ccf0b2986ad99223339cf09900e84dc44a7d8e9eea658f8d546e4969b00511",
    },
    ("python-craft", "14405e8153f8142194c0db144bb18d27dedddffc60a38a48f5b777e1c6216e5a"): {
        "f194f048da2f4b7d31c402b279901462261ebbda7c50010d8629f3ab6e02b7de",
    },
    ("python-craft", "1d4b4dadd75990558b1452af4d3b3bf1cd16e3d9053b4b1376c8226ae1d350eb"): {
        "7cb9a15cb2a5a3b1c9da396c11f691e2081d1877b135b4f99681d0a581db940f",
    },
    ("python-craft", "6b570cf06bcc1c0ffbdcd4bd98d5a5e13c0b0d7d5331eeacf3b292184b149a3e"): {
        "89b03b70c2351690eab65477adeb9a79cf2f1491a8b9b4a73a2d6babd62db375",
    },
    ("python-craft", "4346eb38cf51b753119f3f013d7ae0f1b14f01b121cd83c5e52a58eeb856358a"): {
        "4d9d5f37407e6a2f0c05414ebfff4714f7a08aaec3e11ca9c4b304bcfa8b69c9",
    },
    ("design-direction", "af2d4cf608a6cce92294eca2a5ff5d1d123cb6b1eb0292ffd8aa44c019342fcf"): {
        "2e7f25e3a8dc9bd2d1ed4e2fab1a669b0ed57f90e864c9103533138c2d185440",
    },
    ("llama-tuning", "7296a3250ad2d2c633f3c02d7c35e9b2a773d4449259e3a8052591fac1717411"): {
        "1c75d8a6961b956264d23ae802f8f5a099d441f44450d482e9252b4f6d3cd855",
    },
    ("llama-tuning", "fbc0cd9b41fd4c8b700d8200be7cd8da599a2b3b060dfdd0c21b503513a4b1a8"): {
        "b322c7d4b96324e878f3f1adc11949ec144235374ed4192c407fd70b3f9114c9",
    },
    ("presentation-design", "15f23523f1f330cdbec16a11405852a98bf1962b8c55c9c7cfe3d0824927df86"): {
        "c9dcbbbc3bb4e4258a5f9ff39694f8bbd28f7437f2d1cedc119f0169d8c7703c",
        "b46c6089e17edfa10362cb4199110c51d3ef31cf1b7b2f560dc6ac93c4cf7d51",
        "ba3050461cf5259ccc45fd272d0d542636b1abd343fcf27eae806ba81f90e703",
        "dbce5886363189e23ddca33d3945bd1ae158fa75333386748d1784afd3fb20a5",
    },
    ("presentation-design", "4484aa20649b343f7fe3b6b163114deaf21a9879f0ad350e0dfacd77ab945540"): {
        "57ff409a38a23b915b1e6912a945905f2f8bd091157488397ade3e3732b55a94",
    },
    ("presentation-design", "8f9f8486197e2571712f35117840f39342ec871cb4b95956b578b092652e9458"): {
        "da215d4d64e9f7cd86482548972c3df7a44f8aafa59ff395e3ccfc7bb6a08d9c",
        "ecb406d96db02277db6c3fa51691c56c5d3fe367390e3e45d4bd6970d90d806d",
    },
    ("python-craft", "18757ef85aceda8228c9cc0cc6449ab95608d7a9a6b50ccf358469060f4f7983"): {
        "6622e13cbcdbd5fa1ea1160f339105def411ae498d362cbf3afd18400e1fed8d",
    },
    ("python-craft", "91aeca3d88e42966f3d09a1def14f2a6f8f7c3abdcb7f72c1fe70b1ab1fe222e"): {
        "650475ed15fb3c14b5b7fd5cb6a5279f6fd8c68cc9e41a8b32c645526f5462bc",
    },
}


def _matches_bundle(folder: Path, expected: set[str]) -> bool:
    """Verify each file and directory before replacing a retired attachment layout."""
    entries: dict[str, str] = {}
    pending = [folder]
    try:
        while pending:
            for item in pending.pop().iterdir():
                if len(entries) >= 128 or item.is_symlink():
                    return False
                key = item.relative_to(folder).as_posix()
                if item.is_dir():
                    entries[key] = "directory"
                    pending.append(item)
                elif item.is_file() and item.stat().st_size <= 256 * 1024:
                    entries[key] = hashlib.sha256(item.read_bytes()).hexdigest()
                else:
                    return False
        digest = hashlib.sha256()
        for key, value in sorted(entries.items()):
            digest.update(key.encode() + b"\0" + value.encode() + b"\0")
        return digest.hexdigest() in expected
    except (OSError, UnicodeError):
        return False


def _original_guide(target: Path, versions: set[str], source: Path) -> bool:
    guide = target / "SKILL.md"
    if not versions or not target.is_dir() or guide.is_symlink() or not guide.is_file():
        return False
    if guide.stat().st_size > 65536:
        return False
    content = guide.read_bytes().replace(b"\r\n", b"\n")
    revision = hashlib.sha256(content).hexdigest()
    legacy = PREVIOUS_BUNDLES.get((target.name, revision))
    if legacy and _matches_bundle(target, legacy):
        return True
    return revision in versions and _same_tree(
        source, target, guide_only=True, previous_root=target.parent
    )


def sync_bundled(
    source: Path, root: Path, *, missing_only: bool = False,
    previous_guides: dict[str, set[str]] | None = None, exclude=frozenset(),
    previous: Path | None = None,
) -> int:
    """During deployment, only replace skills identical to the previous bundle."""
    if not source.is_dir():
        raise FileNotFoundError(f"нет каталога поставки {source}")
    target_root = _local(root, root / "core")
    target_root.mkdir(parents=True, exist_ok=True)
    with write_guard(root), tempfile.TemporaryDirectory(dir=root, prefix=".sync-") as tmp:
        changes = []
        count = 0
        for folder in sorted(source.iterdir()):
            if folder.name in exclude or not (folder / "SKILL.md").is_file():
                continue
            if folder.is_symlink() or any(p.is_symlink() for p in folder.rglob("*")):
                raise ValueError(f"Ссылка в поставке навыка {folder.name}")
            count += 1
            target = _local(root, target_root / _part(folder.name))
            if missing_only and target.exists():
                versions = (previous_guides or {}).get(folder.name)
                if not versions or not _original_guide(target, versions, folder):
                    continue
            if previous is not None and target.exists():
                old = previous / folder.name
                if (previous.is_symlink() or old.is_symlink() or not old.is_dir()
                        or old.samefile(target) or any(p.is_symlink() for p in old.rglob("*"))
                        or not _same_tree(old, target)):
                    continue
            stage = Path(tmp) / folder.name
            shutil.copytree(folder, stage, ignore=shutil.ignore_patterns("__pycache__", "*.bak.md"))
            backup = None
            if target.exists():
                active = _local(root, target / "SKILL.md")
                if not active.is_file():
                    raise ValueError(f"Вместо навыка {folder.name} обнаружен другой каталог")
                if _same_tree(stage, target):
                    continue
                saved = _archive(root, folder.name, active, "синхр")
                backup = saved.with_suffix(".bundle")
            changes.append((stage, target, backup))
        applied = []
        try:
            for stage, target, backup in changes:
                if backup:
                    target.rename(backup)
                applied.append((stage, target, backup))
                stage.rename(target)
        except OSError:
            for stage, target, backup in reversed(applied):
                if not stage.exists():
                    target.rename(stage)
                if backup:
                    backup.rename(target)
            raise
    return count

def _same_tree(stage: Path, target: Path, *, guide_only=False, previous_root: Path | None = None) -> bool:
    """Allow known prior attachment versions only during a stock guide upgrade."""
    comparison = filecmp.dircmp(stage, target, ignore=["SKILL.md"] if guide_only else [])
    if comparison.left_only or comparison.right_only or comparison.common_funny:
        return False
    for name in comparison.common:
        left, right = stage / name, target / name
        if right.is_symlink() or left.is_dir() != right.is_dir():
            return False
        if left.is_dir():
            if not _same_tree(left, right, previous_root=previous_root):
                return False
        elif not right.is_file():
            return False
        elif not filecmp.cmp(left, right, shallow=False):
            if previous_root is None or right.stat().st_size > 65536:
                return False
            known = PREVIOUS_FILES.get(right.relative_to(previous_root).as_posix())
            if not known or hashlib.sha256(right.read_bytes()).hexdigest() not in known:
                return False
    return True
