"""Build, capture, review and version design projects."""

from __future__ import annotations

import html.parser
import json
import logging
import re
import shutil
import struct
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from ely.core.studio_store import atomic_write, revision, write_guard

from .colors import contrast, from_hex

_log = logging.getLogger("ely.design.studio")

LIB = Path(__file__).resolve().parent / "presentation/lib"
if not LIB.is_dir():
    LIB = Path(__file__).resolve().parents[3] / "bundled_skills/presentation-design/lib"

SIZES = {"desk": (1440, 900), "tablet": (820, 1180), "phone": (390, 844),
         "full": (1440, 3000)}
RENDER_TIMEOUT = 90
_RENDER_LOCK = threading.Lock()

STARTER = """<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<link rel="stylesheet" href="lib/tokens.css">
<style>
/* Бриф — ниже, его строки <link>/<style> вставь как есть. */
</style>
</head>
<body>
<main>
  <h1>{title}</h1>
  <p>Заготовка: перестрой по брифу.</p>
</main>
</body>
</html>
"""

def slug_of(title: str) -> str:
    """Limit directory names to 40 Latin or Cyrillic letters, digits and hyphens."""
    base = re.sub(r"[^0-9a-zа-яё]+", "-", (title or "").lower()).strip("-")
    return (base or "макет")[:40]

def _is_project(folder: Path) -> bool:
    return not folder.is_symlink() and all(
        not path.is_symlink() and path.is_file()
        for path in (folder / "index.html", folder / "meta.json")
    )

def project_dir(home: Path, slug: str) -> Path:
    """Only open an HTML project, never a runtime or document store."""
    if (not slug or "/" in slug or "\\" in slug or ":" in slug or ".." in slug
            or slug.startswith(".") or "\x00" in slug):
        raise ValueError(f"плохое имя проекта: {slug!r}")
    folder = home / slug
    if not _is_project(folder):
        raise ValueError(f"нет проекта «{slug}» — начни с design_new")
    return folder

def meta_of(folder: Path) -> dict:
    if not _is_project(folder):
        raise ValueError("Недоступны файлы HTML-проекта")
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    if (not isinstance(meta, dict) or not isinstance(meta.get("versions"), list)
            or not all(isinstance(meta.get(key, ""), str) for key in ("title", "purpose"))):
        raise ValueError("Повреждено описание HTML-проекта")
    revision(meta.get("created", 0))
    for row in meta["versions"]:
        if not isinstance(row, dict) or type(row.get("n")) is not int or row["n"] < 1:
            raise ValueError("Повреждена история HTML-проекта")
        revision(row.get("at"))
    return meta

def _write_meta(folder: Path, meta: dict) -> None:
    atomic_write(folder / "meta.json", json.dumps(meta, ensure_ascii=False, indent=1))

def create(home: Path, title: str, brief: str = "", purpose: str = "",
           kind: str = "page") -> Path:
    """Create a project with a template and brief, numbering duplicate names."""
    home.mkdir(parents=True, exist_ok=True)
    slug = slug_of(title)
    n = 2 if slug in {"docs", "runtime", "trash"} else 1
    while True:
        folder = home / (slug if n == 1 else f"{slug}-{n}")
        try:
            folder.mkdir()
            break
        except FileExistsError:
            n += 1
    if LIB.is_dir():
        shutil.copytree(LIB, folder / "lib", ignore=shutil.ignore_patterns("_src"))
    from .starters import starter
    (folder / "index.html").write_text(starter(title, kind), encoding="utf-8")
    _write_meta(folder, {"title": title, "purpose": purpose, "brief": brief,
                         "kind": kind, "created": time.time(), "versions": []})
    return folder

def html_escape(text: str) -> str:
    return (text or "").replace("&", "&amp;").replace("<", "&lt;") \
        .replace(">", "&gt;")

def _last_number(versions: list[dict]) -> int:
    return max((row["n"] for row in versions), default=0)

def save(folder: Path, page: str, note: str = "") -> int:
    """Write a numbered snapshot and keep only the latest 30 notes."""
    if not _is_project(folder):
        raise ValueError("Недоступны файлы HTML-проекта")
    with write_guard(folder):
        meta = meta_of(folder)
        versions = list(meta.get("versions") or [])
        number = _last_number(versions) + 1
        snapshot = folder / f"v{number}.html"
        while snapshot.exists() or snapshot.is_symlink():
            number += 1
            snapshot = folder / f"v{number}.html"
        versions.append({"n": number, "at": time.time(), "note": note[:200]})
        meta["versions"] = versions[-30:]
        index = folder / "index.html"
        with tempfile.TemporaryDirectory(dir=folder, prefix=".revision-") as tmp:
            stage = Path(tmp)
            _write_meta(stage, meta)
            atomic_write(stage / "index.html", page)
            backup = stage / "previous.html"
            shutil.copy2(index, backup)
            for name in SIZES:
                (folder / f"shot-{name}.png").unlink(missing_ok=True)
            atomic_write(snapshot, page)
            (stage / "index.html").replace(index)
            try:
                (stage / "meta.json").replace(folder / "meta.json")
            except OSError:
                backup.replace(index)
                raise
        return number

def _complete_shot(path: Path, width: int, height: int) -> bool:
    if path.is_symlink() or not path.is_file():
        return False
    with path.open("rb") as image:
        if image.read(24) != b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + struct.pack(">II", width, height):
            return False
        image.seek(-12, 2)
        return image.read() == b"\0\0\0\0IEND\xaeB`\x82"

def render(folder: Path, page: str = "index.html") -> dict[str, Path]:
    """Only publish Firefox captures if the viewed revision is still current."""
    firefox = shutil.which("firefox")
    if not firefox or not _is_project(folder):
        return {}
    source = folder / page
    if source.parent != folder or source.is_symlink() or not source.is_file():
        return {}
    shots: dict[str, Path] = {}
    try:
        with _RENDER_LOCK, tempfile.TemporaryDirectory(dir=folder, prefix=".capture-") as stage:
            with write_guard(folder):
                original = source.read_bytes()
                metadata = (folder / "meta.json").read_bytes()
            with tempfile.TemporaryDirectory(prefix="ely-ff-") as prof:
                for name, (width, height) in SIZES.items():
                    out = Path(stage) / f"shot-{name}.png"
                    try:
                        run = subprocess.run(
                            [firefox, "--headless", "--no-remote", "--profile", prof,
                             "--screenshot", str(out), f"--window-size={width},{height}",
                             source.resolve().as_uri()],
                            capture_output=True, timeout=RENDER_TIMEOUT, check=False)
                        if run.returncode == 0 and _complete_shot(out, width, height):
                            shots[name] = out
                    except (OSError, subprocess.SubprocessError) as error:
                        _log.warning("Firefox preview %s failed: %s", name, error)
            with write_guard(folder):
                if (not _is_project(folder) or source.read_bytes() != original
                        or (folder / "meta.json").read_bytes() != metadata):
                    return {}
                return {name: out.replace(folder / out.name) for name, out in shots.items()}
    except (OSError, ValueError) as error:
        _log.warning("Could not update design previews: %s", error)
        return {}

class _Outline(html.parser.HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.heads: list[tuple[int, str]] = []
        self.tags: dict[str, int] = {}
        self.no_alt = 0
        self.scripts: list[str] = []
        self.meta: set[str] = set()
        self.lang = ""
        self._head: int = 0
        self._text: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self.tags[tag] = self.tags.get(tag, 0) + 1
        if tag == "html":
            self.lang = a.get("lang") or ""
        if tag == "img" and not (a.get("alt") or "").strip():
            self.no_alt += 1
        if tag == "script" and a.get("src"):
            self.scripts.append(str(a["src"]))
        if tag == "meta":
            self.meta.add((a.get("name") or ("charset" if "charset" in a
                                              else "")).lower())
        if re.fullmatch(r"h[1-6]", tag):
            self._head, self._text = int(tag[1]), []

    def handle_endtag(self, tag):
        if re.fullmatch(r"h[1-6]", tag) and self._head:
            self.heads.append((self._head, " ".join("".join(self._text).split())))
            self._head = 0

    def handle_data(self, data):
        if self._head:
            self._text.append(data)

_VAR = re.compile(r"--([\w-]+)\s*:\s*(#[0-9a-fA-F]{3,8})\b")
_TEXT_TOKENS = ("text", "fg", "ink", "color", "body-text", "muted", "accent")
_BG_TOKENS = ("bg", "background", "paper", "surface", "base", "canvas")
_TINY = re.compile(r"font-size\s*:\s*(\d+(?:\.\d+)?)px", re.I)

def _hex6(code: str) -> str:
    code = code.lstrip("#")
    if len(code) in (3, 4):
        code = "".join(c * 2 for c in code[:3])
    return "#" + code[:6]

def contrast_pairs(page: str) -> list[tuple[str, str, float]]:
    """Pair CSS text and background variables and calculate their WCAG contrast."""
    tokens = {name.lower(): _hex6(value) for name, value in _VAR.findall(page)}
    texts = {k: v for k, v in tokens.items() if any(t == k or k.endswith(t)
                                                   for t in _TEXT_TOKENS)}
    grounds = {k: v for k, v in tokens.items() if any(t == k or k.endswith(t)
                                                     for t in _BG_TOKENS)}
    out = []
    for tk, tv in texts.items():

        if tk.endswith("-ink") and tk[:-4] in tokens:
            try:
                out.append((tk, tk[:-4], contrast(from_hex(tv),
                                                   from_hex(tokens[tk[:-4]]))))
            except (ValueError, IndexError):
                pass
            continue
        for bk, bv in grounds.items():
            try:
                out.append((tk, bk, contrast(from_hex(tv), from_hex(bv))))
            except (ValueError, IndexError):
                continue
    return out

def audit(page: str) -> list[str]:
    """Report issues detectable in source, returning an empty list when none are found."""
    found: list[str] = []
    outline = _Outline()
    try:
        outline.feed(page)
    except Exception as fault:                                    # noqa: BLE001
        _log.warning("studio.audit: %s", fault)
        return [f"страница не разобралась: {fault}"]
    if not page.lstrip().lower().startswith("<!doctype html"):
        found.append("нет <!doctype html> — браузер включит режим причуд")
    if outline.lang != "ru":
        found.append("<html lang=\"ru\"> не задан — переносы и озвучка "
                     "пойдут по-английски")
    if "viewport" not in outline.meta:
        found.append("нет meta viewport — на телефоне страница уменьшится "
                     "до нечитаемой")
    h1 = [h for h in outline.heads if h[0] == 1]
    if len(h1) != 1:
        found.append(f"заголовков h1: {len(h1)} — нужен ровно один")
    jumps = [(a, b) for (a, _), (b, _) in zip(outline.heads, outline.heads[1:], strict=False)
             if b > a + 1]
    if jumps:
        found.append(f"заголовки прыгают через уровень (h{jumps[0][0]} → "
                     f"h{jumps[0][1]})")
    if outline.no_alt:
        found.append(f"картинок без alt: {outline.no_alt}")
    outside = [s for s in outline.scripts if s.startswith(("http:", "//"))]
    if outside:
        found.append(f"скрипты по http: {', '.join(outside[:3])}")
    for tk, bk, ratio in contrast_pairs(page):
        need = 3.0 if "accent" in tk or "muted" in tk else 4.5
        if ratio < need:
            found.append(f"контраст --{tk} на --{bk}: {ratio:.2f}:1 "
                         f"(нужно ≥ {need}:1)")
    tiny = sorted({float(x) for x in _TINY.findall(page) if float(x) < 12})
    if tiny:
        found.append(f"шрифт мельче 12px: {', '.join(f'{x:g}px' for x in tiny)}")
    if len(re.sub(r"<[^>]+>", " ", page).split()) < 12:
        found.append("текста почти нет — макет пустой")
    found += craft_issues(page)
    return found

_HEX = re.compile(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b")
_FONTS = re.compile(r"font-family\s*:\s*([^;}]+)", re.I)
_PX = re.compile(r"(?:margin|padding|gap)[\w-]*\s*:\s*([^;}]+)", re.I)
_INTERACTIVE = re.compile(r"<(?:a|button|input|select|textarea)\b", re.I)

def craft_issues(page: str) -> list[str]:
    """Evaluate palette, typography, rhythm and interaction states."""
    out: list[str] = []
    colors = {_hex6(c).lower() for c in _HEX.findall(page)}
    if len(colors) > 16:
        out.append(f"цветов в коде {len(colors)} — палитра расползлась: "
                   "держи 5–8 через переменные")
    families = {f.strip().split(",")[0].strip(" '\"").lower()
                for f in _FONTS.findall(page) if "var(" not in f}
    if len(families) > 3:
        out.append(f"шрифтов {len(families)} — больше двух-трёх не нужно")
    odd = set()
    for value in _PX.findall(page):
        for n in re.findall(r"(\d+)px", value):
            if int(n) > 2 and int(n) % 4:
                odd.add(int(n))
    if len(odd) > 3:
        out.append("отступы вне шкалы 4/8 px: "
                   + ", ".join(f"{n}px" for n in sorted(odd)[:6])
                   + " — ритм рвётся")
    if _INTERACTIVE.search(page) and ":focus" not in page:
        out.append("нет видимого фокуса (:focus-visible) — с клавиатуры не "
                   "видно, где ты")
    if re.search(r"<(?:a|button)\b", page, re.I) and ":hover" not in page:
        out.append("у ссылок и кнопок нет состояния наведения")
    inline = len(re.findall(r"\sstyle=\"", page))
    if inline > 8:
        out.append(f"инлайн-стилей {inline} — вынеси в классы")
    if "prefers-color-scheme" not in page and "data-theme" not in page:
        out.append("нет тёмной темы (prefers-color-scheme) — не обязательно, "
                   "но к месту")
    return out

def outline_text(page: str) -> str:
    """Summarize the page structure with headings and element counts."""
    outline = _Outline()
    try:
        outline.feed(page)
    except Exception as fault:                                    # noqa: BLE001
        _log.warning("studio.outline_text: %s", fault)
        return ""
    heads = "; ".join(f"h{n}: {t[:60]}" for n, t in outline.heads[:10])
    blocks = ", ".join(f"{t}×{n}" for t, n in sorted(outline.tags.items())
                       if t in ("section", "article", "nav", "header",
                                "footer", "img", "svg", "button", "form",
                                "table", "figure"))
    return f"заголовки — {heads or 'нет'}; блоки — {blocks or 'нет'}"

def projects(home: Path) -> list[dict]:
    """List projects with the most recent first."""
    if not home.is_dir():
        return []
    out = []
    for folder in home.iterdir():
        if folder.name.startswith(".") or not _is_project(folder):
            continue
        try:
            meta = meta_of(folder)
        except (OSError, ValueError, OverflowError) as error:
            _log.warning("Skipping unreadable design project %s: %s", folder.name, error)
            continue
        versions = meta["versions"]
        out.append({"slug": folder.name, "title": meta.get("title") or folder.name,
                    "purpose": meta.get("purpose") or "",
                    "versions": _last_number(versions),
                    "at": float(versions[-1]["at"]) if versions
                    else float(meta.get("created") or 0),
                    "desk": (folder / "shot-desk.png").exists(),
                    "phone": (folder / "shot-phone.png").exists()})
    return sorted(out, key=lambda p: -p["at"])
