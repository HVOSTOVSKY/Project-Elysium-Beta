"""Provide file operations for authorized paths."""

from __future__ import annotations

import re
from pathlib import Path

from ely.kernel import Context, Manifest, Plugin, Risk, tool
from ely.paths import profile_home

MAX_READ = 400
MAX_BYTES = 400_000

def _resolve(path: str) -> Path:
    return Path(path).expanduser().resolve()

SOURCE_MARKS = ("install.sh", "pyproject.toml")


def _source_file(roots: tuple[Path, ...], layout: str, relative: Path) -> Path | None:
    """Suggest only an existing, unambiguous file in a project checkout."""
    for source in roots:
        if not all((source / mark).is_file() for mark in SOURCE_MARKS):
            continue
        candidates = [source / relative]
        if layout == "lib":
            candidates.append(source / "src" / relative)
        elif layout == "plugins":
            candidates = [source / "plugins" / relative]
            candidates.extend(group / relative for group in (source / "modules").glob("*"))
        matches = [item for item in candidates if item.is_file()
                   and item.resolve().is_relative_to(source.resolve())]
        if len(matches) == 1:
            return matches[0]
    return None


def warn_if_installed(path: Path, *, home: Path | None = None, workdir: Path | None = None) -> str:
    try:
        home = (home or profile_home()).resolve()
        parts = path.resolve().relative_to(home).parts
        if len(parts) < 2 or parts[0] not in {"app", "lib", "plugins"}:
            return ""
        installed = home / parts[0]
        if parts[0] == "plugins" and not (installed / parts[1] / "plugin.toml").is_file():
            return ""
    except (OSError, ValueError, RuntimeError):
        return ""

    try:
        roots = (workdir,) if workdir is not None else (home / "workspace", Path.cwd())
        source = _source_file(roots, parts[0], Path(*parts[1:]))
    except (OSError, RuntimeError):
        source = None
    where = f" Файл в исходниках: {source}" if source else ""
    return (f"\n\nВНИМАНИЕ: это УСТАНОВЛЕННАЯ КОПИЯ ({installed}). "
            f"Следующая установка через install.sh или обновление может затереть правки. "
            f"Перенеси их в исходники.{where}")


def _loose_find(text: str, wanted: str, inner: bool = False) -> list[tuple[int, int]]:

    lines = wanted.strip("\n").splitlines()
    if not lines:
        return []
    parts = []
    for line in lines:
        core = line.strip()
        if not core:
            parts.append(r"[ \t]*")
            continue
        body = (r"[ \t]+".join(re.escape(tok) for tok in core.split())
                if inner else re.escape(core))
        parts.append(r"[ \t]*" + body + r"[ \t]*")
    return [(m.start(), m.end())
            for m in re.finditer(r"\r?\n".join(parts), text)]

def _reindent(new: str, old: str, found: str) -> str:

    def отступ(block: str) -> str:
        for line in block.splitlines():
            if line.strip():
                return line[:len(line) - len(line.lstrip())]
        return ""

    было, стало = отступ(old), отступ(found)
    if было == стало:
        return new
    lines = new.splitlines()
    if было and all(not ln.strip() or ln.startswith(было) for ln in lines):
        сдвинуто = [ln if not ln.strip() else стало + ln[len(было):]
                    for ln in lines]
    else:

        свой = min((len(ln) - len(ln.lstrip()) for ln in lines if ln.strip()),
                   default=0)
        сдвинуто = [ln if not ln.strip() else стало + ln[свой:] for ln in lines]
    return "\n".join(сдвинуто) + ("\n" if new.endswith("\n") else "")

def _closest(text: str, wanted: str, span: int = 6) -> str:

    head = next((line for line in wanted.splitlines() if line.strip()), "")
    if not head:
        return ""
    needle = head.split()
    lines = text.splitlines()
    best, score = -1, 0.0
    for i, line in enumerate(lines):
        words = line.split()
        if not words:
            continue
        common = len(set(needle) & set(words))
        near = common / max(len(needle), len(words))
        if near > score:
            best, score = i, near
    if best < 0 or score < 0.5:
        return ("\n\nПохожего места в файле не нашлось — возможно, файл "
                "не тот или его уже поменяли.")
    start = max(0, best - 1)
    chunk = "\n".join(f"{n + 1:>5}  {lines[n]}"
                      for n in range(start, min(len(lines), start + span)))
    return (f"\n\nСамое похожее место (строка {best + 1}, совпадение "
            f"{score:.0%}) — СКОПИРУЙ ОТСЮДА, вместе с отступами:\n{chunk}")

class FilesPlugin(Plugin):
    manifest = Manifest(name="fs", version="0.1.0")

    def setup(self, ctx: Context) -> None:
        self.ctx = ctx
        self.scratch = ctx.cfg.paths.scratch

    def _warning(self, path: Path) -> str:
        cfg = getattr(self.ctx, "cfg", None)
        paths = getattr(cfg, "paths", None)
        return warn_if_installed(path, home=getattr(paths, "home", None),
                                 workdir=getattr(paths, "workdir", None))

    @tool("Read a file. Use offset and limit for long files and inspect the original before "
          "editing.",
          core=True)
    def read_file(self, path: str, offset: int = 1, limit: int = MAX_READ) -> str:
        p = _resolve(path)
        if not p.exists():
            return f"ОШИБКА: нет файла {p}"
        if p.is_dir():
            return f"ОШИБКА: {p} — это каталог, используй list_dir"
        if p.stat().st_size > MAX_BYTES:
            return (f"ОШИБКА: файл большой ({p.stat().st_size} Б). "
                    f"Ищи через search_files или обрабатывай execute_code без "
                    f"загрузки содержимого в контекст")
        try:
            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError as e:
            return f"ОШИБКА чтения: {e}"
        start = max(1, offset)
        chunk = lines[start - 1:start - 1 + limit]
        body = "\n".join(f"{start + i:>5}\t{ln}" for i, ln in enumerate(chunk))
        tail = ""
        if start - 1 + limit < len(lines):
            tail = f"\n… ещё {len(lines) - (start - 1 + limit)} строк, всего {len(lines)}"
        return body + tail if body else "(пусто)"

    @tool("Write a file. Mode create refuses to overwrite, append adds another chunk, overwrite "
          "replaces the whole file. Prefer patch for small edits.",
          risk=Risk.WRITE, core=True, side_effects=True)
    def write_file(self, path: str, content: str, overwrite: bool = False,
                   mode: str = "create") -> str:
        p = _resolve(path)
        if overwrite and mode == "create":
            mode = "overwrite"
        if mode not in {"create", "append", "overwrite"}:
            return "ОШИБКА: mode бывает create, append или overwrite"
        if p.exists() and mode == "create":
            return (f"ОШИБКА: {p} уже существует. Правь через patch, дописывай "
                    f"через mode=append или замени через mode=overwrite.")
        p.parent.mkdir(parents=True, exist_ok=True)
        if mode == "append":
            with p.open("a", encoding="utf-8") as handle:
                handle.write(content)
            action = "дописано"
        else:
            p.write_text(content, encoding="utf-8")
            action = "записано"
        return (f"{action} {p} ({len(content)} символов, "
                f"{content.count(chr(10)) + 1} строк в этой части)"
                + self._warning(p))

    @tool("Replace an exact, unambiguous old fragment with new text. Read the file first.",
          risk=Risk.WRITE, core=True, side_effects=True)
    def patch(self, path: str, old: str, new: str) -> str:
        p = _resolve(path)
        if not p.exists():
            return f"ОШИБКА: нет файла {p}"
        text = p.read_text(encoding="utf-8", errors="replace")
        count = text.count(old)
        if count == 0:

            for inner in (False, True):
                места = _loose_find(text, old, inner=inner)
                if len(места) > 1:
                    return (f"ОШИБКА: похожих мест {len(места)}, точного нет. "
                            f"Возьми кусок длиннее, чтобы он стал уникальным.")
                if len(места) == 1:
                    начало, конец = места[0]
                    правка = _reindent(new, old, text[начало:конец])
                    p.write_text(text[:начало] + правка + text[конец:],
                                 encoding="utf-8")
                    return (f"обновлено {p} по НЕТОЧНОМУ совпадению: твой "
                            f"фрагмент отличался пробелами или отступами, "
                            f"остальное совпало. Перечитай участок и убедись, "
                            f"что вышло именно то." + self._warning(p))
            hint = _closest(text, old)
            return ("ОШИБКА: фрагмент не найден. Прочитай файл и скопируй "
                    "точный текст, включая отступы." + hint)
        if count > 1:
            return (f"ОШИБКА: фрагмент встречается {count} раз. Возьми более длинный "
                    f"кусок, чтобы он стал уникальным.")
        p.write_text(text.replace(old, new, 1), encoding="utf-8")
        delta = len(new) - len(old)
        return (f"обновлено {p} ({delta:+d} символов). Перечитай участок и "
                f"проверь." + self._warning(p))

    @tool("List a directory to the specified depth.")
    def list_dir(self, path: str = ".", depth: int = 1) -> str:
        root = _resolve(path)
        if not root.is_dir():
            return f"ОШИБКА: {root} не каталог"
        skip = {".git", "__pycache__", "node_modules", ".venv", ".mypy_cache"}
        out = []
        for p in sorted(root.rglob("*")):
            rel = p.relative_to(root)
            if len(rel.parts) > depth or set(rel.parts) & skip:
                continue
            out.append(f"{'  ' * (len(rel.parts) - 1)}{rel.name}"
                       f"{'/' if p.is_dir() else f'  {p.stat().st_size} Б'}")
            if len(out) >= 300:
                out.append("… обрезано на 300 записях")
                break
        return "\n".join(out) or "(пусто)"

    @tool("Search files for a pattern under path, optionally narrowing by glob and result count.", core=True)
    def search_files(self, pattern: str, path: str = ".", glob: str = "*",
                     limit: int = 50) -> str:
        root = _resolve(path)
        try:
            rx = re.compile(pattern)
        except re.error as e:
            return f"ОШИБКА в регулярном выражении: {e}"
        skip = {".git", "__pycache__", "node_modules", ".venv"}
        hits = []
        for p in root.rglob(glob):
            if not p.is_file() or set(p.parts) & skip or p.stat().st_size > MAX_BYTES:
                continue
            try:
                for n, line in enumerate(p.read_text(encoding="utf-8",
                                                     errors="replace").splitlines(), 1):
                    if rx.search(line):
                        hits.append(f"{p}:{n}: {line.strip()[:160]}")
                        if len(hits) >= limit:
                            return "\n".join(hits) + f"\n… обрезано на {limit}"
            except OSError:
                continue
        return "\n".join(hits) or "совпадений нет"
