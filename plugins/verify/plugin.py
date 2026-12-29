"""Track required code checks."""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import threading
import time
import tomllib
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from ely.kernel import Context, Manifest, Plugin, Risk, hook, tool

from .chain import PARSERS, missing_tools

if TYPE_CHECKING:
    from .grammar import Grammar

SCRIPT_BLOCK = re.compile(
    r"<script\b(?![^>]*\bsrc=)(?![^>]*type=[\"'](?!text/javascript|module))"
    r"[^>]*>(.*?)</script>", re.S | re.I)
ESLINT_CONFIG = Path(__file__).with_name("eslint.config.mjs")
RUFF_DEFAULT = Path(__file__).with_name("ruff.default.toml")
MYPY_DEFAULT = Path(__file__).with_name("mypy.default.ini")

CODE_SUFFIXES = {".py", ".js", ".ts", ".jsx", ".tsx", ".go", ".rs", ".sh",
                 ".c", ".cpp", ".h", ".java", ".rb", ".php", ".sql",

                 ".html", ".htm", ".css",

                 ".json", ".toml"}

PROSE_SUFFIXES = {".md", ".txt", ".rst"}

CHECK_DEADLINE = 5.0
_CHECK_UNTIL: ContextVar[float | None] = ContextVar("verify_check_until", default=None)

WATCHED_SUFFIXES = CODE_SUFFIXES | set(PARSERS) | PROSE_SUFFIXES
STEP_TIMEOUT = 300

BLOCKING = ("синтаксис", "линтер", "типы", "разбор", "сценарий")

FINISH_RETRIES = 2

LEADING_CD = re.compile(r"^\s*cd\s+(\"[^\"]+\"|'[^']+'|[^\s;&|]+)\s*(?:&&|;)")

@dataclass
class Step:
    name: str
    cmd: list[str]
    ok: bool = False
    output: str = ""
    skipped: str = ""

@dataclass
class Report:
    path: str
    steps: list[Step] = field(default_factory=list)
    passed: bool = True

    def text(self) -> str:
        lines = [f"Проверка {self.path}:"]
        for s in self.steps:
            if s.skipped:
                lines.append(f"  — {s.name}: пропущено ({s.skipped})")
            elif s.ok:
                lines.append(f"  ✓ {s.name}")
            else:
                lines.append(f"  ✗ {s.name}")
                lines.append("    " + s.output.strip()[:1200].replace("\n", "\n    "))
        if not any(not step.skipped for step in self.steps):
            lines.append("Проверка не выполнена. Нет доступных проверок для этого пути.")
        elif self.passed:
            lines.append("Всё зелёное.")
        else:
            lines.append("Ниже красного не иди: сначала почини это, "
                         "потом продолжай.")
        return "\n".join(lines)

_RUNNER = (
    "import subprocess,sys\n"
    "py=[a for a in sys.argv[1:] if not a.startswith('script:')]\n"
    "sc=[a[7:] for a in sys.argv[1:] if a.startswith('script:')]\n"
    "rc=0\n"
    "if py: rc|=subprocess.call([sys.executable,'-m','pytest','-x','-q',"
    "'-p','no:cacheprovider',*py])\n"
    "for f in sc:\n"
    "    print('== '+f, flush=True)\n"
    "    rc|=subprocess.call([sys.executable,f])\n"
    "sys.exit(1 if rc else 0)\n")

def _has_pytest() -> bool:
    import importlib.util
    return importlib.util.find_spec("pytest") is not None

class VerifyPlugin(Plugin):
    locale = "ru"
    ru = True

    manifest = Manifest(name="verify", version="0.2.0",
                        provides=["tool:verify_code", "hook:tool.post",
                                  "hook:turn.end", "hook:prompt.build",
                                  "hook:message.out"])

    def setup(self, ctx: Context) -> None:
        self.ctx = ctx
        self.locale = getattr(ctx.cfg, "locale", "ru")
        self.ru = self.locale == "ru"
        self.log = ctx.log

        self._last_troubles: dict[str, list[str]] = {}
        raw = getattr(ctx.cfg, "verify", None) or {}
        self.enabled = raw.get("enabled", True)

        self.autocheck = bool(raw.get("autocheck", True))

        self.polish_reply = bool(raw.get("polish", True))

        # Keep LanguageTool opt-in. The development host measured 270–620 MB for its server.
        self.grammar_check = bool(raw.get("grammar", False))

        self._grammar: Grammar | None = None

        self._polished_reply = ""

        self.app = None
        self.timeout = float(raw.get("timeout_sec", STEP_TIMEOUT))
        self.touched: set[Path] = set()
        self.verified: set[Path] = set()

        self._run_hinted: set[tuple[str, Path]] = set()
        self.workdir = Path(str(getattr(getattr(ctx.cfg, "paths", None),
                                        "workdir", "") or Path.home()))

        self._before: dict[tuple[str, str],
                           tuple[Path | None, dict[Path, float | None]]] = {}

        self._red: dict[str, dict[Path, list[str]]] = {}
        self._retries: dict[str, int] = {}

        self.recent: list[dict] = []
        self.gate_day: dict[str, str | int] = {
            "day": time.strftime("%Y-%m-%d"), "returns": 0, "red_out": 0}
        self.last_report: Report | None = None

    def health(self) -> tuple[bool, str]:
        tools = [t for t in ("ruff", "pytest", "mypy", "node", "cargo")
                 if shutil.which(t)]
        return True, ("доступны: " + ", ".join(tools)) if tools else "нечем проверять"

    def _named_files(self, args: dict) -> tuple[Path | None, list[Path]]:

        base = Path(str(args.get("cwd") or self.workdir)).expanduser()
        command = args.get("command")
        if isinstance(command, str) and (m := LEADING_CD.match(command)):
            folder = Path(m.group(1).strip("\"'")).expanduser()
            base = folder if folder.is_absolute() else base / folder
        found: list[Path] = []
        for key in ("path", "file"):
            if args.get(key):
                found.append(Path(str(args[key])).expanduser())
        for text in (command, args.get("code")):
            if isinstance(text, str):
                found += [Path(t).expanduser() for t in re.findall(
                    r"(?:[~./\w-]+/)?[\w.-]+(?:" + "|".join(
                        re.escape(x) for x in WATCHED_SUFFIXES) + r")\b", text)]
        out: list[Path] = []
        for p in found:
            p = p if p.is_absolute() else base / p
            if p.suffix.lower() in WATCHED_SUFFIXES and p not in out:
                out.append(p)
        return (base if isinstance(command, str) else None), out

    @staticmethod
    def _mtime(path: Path) -> float | None:
        try:
            return path.stat().st_mtime
        except OSError:
            return None

    @hook("tool.pre", priority=99)
    def remember_before(self, ev) -> None:

        if not self.enabled:
            return
        folder, named = self._named_files(ev.get("args") or {})
        key = (str(ev.get("session") or ""), str(ev.get("tool") or ""))
        seen = {p: self._mtime(p) for p in named}

        seen.update(self._listing(folder))
        self._before[key] = (folder, seen)

    @staticmethod
    def _listing(folder: Path | None, limit: int = 2000) -> dict[Path, float | None]:
        """Return modification times of files under review in one directory."""
        out: dict[Path, float | None] = {}
        if folder is None:
            return out
        try:
            for i, entry in enumerate(folder.iterdir()):
                if i >= limit:
                    break
                if entry.suffix.lower() in WATCHED_SUFFIXES and entry.is_file():
                    out[entry] = entry.stat().st_mtime
        except OSError:
            pass
        return out

    def _changed(self, ev) -> list[Path]:
        """Find files created or modified by the call at the named path or nearby."""
        key = (str(ev.get("session") or ""), str(ev.get("tool") or ""))
        snapshot = self._before.pop(key, None)
        if snapshot is None:

            _folder, named = self._named_files(ev.get("args") or {})
            return [p for p in named if p.exists()]
        folder, before = snapshot
        after = {p: self._mtime(p) for p in before}
        after.update(self._listing(folder))
        return [p for p, now in after.items()
                if now is not None and now != before.get(p)]

    @hook("tool.post", priority=99)
    def note_write(self, ev) -> None:
        if not self.enabled or not ev.get("side_effects"):
            self._before.pop((str(ev.get("session") or ""),
                              str(ev.get("tool") or "")), None)
            return
        deadline = time.monotonic() + CHECK_DEADLINE
        changed = self._changed(ev)
        for path in changed:
            self.verified.discard(path)
            if path.suffix.lower() in CODE_SUFFIXES:
                self.touched.add(path)
        if not ev.get("ok") or not self.autocheck:
            return
        token = _CHECK_UNTIL.set(deadline)
        try:
            for index, path in enumerate(changed):
                if time.monotonic() >= deadline:
                    ev.data["result"] = (str(ev.get("result") or "") +
                        f"\nАвтопроверка прервана. Осталось файлов: {len(changed) - index}. "
                        "Вызови verify_code для проверки.")
                    break
                self._check_now(ev, path)
        finally:
            _CHECK_UNTIL.reset(token)

    def _checks_text(self, path: Path) -> bool:
        suffix = path.suffix.lower()
        return (suffix in PARSERS or suffix in {".html", ".htm", ".css"}
                or (self.ru and suffix in PROSE_SUFFIXES))

    def _check_now(self, ev, path: Path) -> None:
        if not self.autocheck:
            return
        started = time.monotonic()
        deadline = _CHECK_UNTIL.get() or (started + CHECK_DEADLINE)
        project = self._project_of(path)
        troubles = self._web_troubles(path)
        attempted = self._checks_text(path)
        for step in self._ladder(path, project, tests=False):
            if step.skipped or step.name not in ("синтаксис", "линтер", "типы"):
                continue
            left = deadline - time.monotonic()
            if left <= 0:
                troubles.append("проверка прервана по времени. Вызови verify_code.")
                break
            attempted = True
            ok, output = self._run(self._narrow(step.cmd), cwd=project, timeout=left)
            if not ok:
                troubles.append(f"{step.name}: {output.strip()[:600]}")
                break
        if not attempted and not troubles:
            self._note_recent(path, "note", "Нет доступной автопроверки.")
            return
        session = str(ev.get("session") or "")
        blocking = [t for t in troubles if t.split(":", 1)[0] in BLOCKING]
        self._note_recent(path, "red" if blocking else
                          ("note" if troubles else "ok"),
                          (blocking or troubles or [""])[0])
        red = self._red.setdefault(session, {})
        if blocking:
            red[path] = blocking
        else:
            red.pop(path, None)
        hint = self._run_hint(ev, path)
        if troubles and all(t.startswith("текст: незнакомые слова — ") for t in troubles):
            ev.data["result"] = str(ev.get("result") or "") + "\n\n" + "\n".join(troubles) + hint
            return
        if not troubles:
            self.verified.add(path)
            if hint:
                ev.data["result"] = str(ev.get("result") or "") + hint
            return

        spent = time.monotonic() - started
        if spent > 4.0:
            self.log.warning(
                "проверка после записи заняла %.1f с при сроке хука 6 с: "
                "замечания по %s могли не дойти до ответа", spent, path.name)
        note = ("\n\nПРОВЕРКА ПОСЛЕ ЗАПИСИ — НАШЛА ОШИБКИ в "
                f"{path.name}:\n" + "\n".join(troubles) +
                "\n(починить сейчас; полная лестница — verify_code)")
        ev.data["result"] = str(ev.get("result") or "") + note + hint

    def _run_hint(self, ev, path: Path) -> str:

        if path.suffix.lower() != ".py":
            return ""
        try:
            home = Path(str(self._require_context().cfg.paths.home))
            if (home / "sandbox") in path.resolve().parents:
                return ""
            text = path.read_text(encoding="utf-8", errors="replace")
        except (OSError, AttributeError):
            return ""
        if "__main__" not in text:
            return ""

        if self._mypy_configured(self._project_of(path)):
            return ""
        key = (str(ev.get("session") or ""), path.parent)
        if key in self._run_hinted:
            return ""
        self._run_hinted.add(key)
        return ("\n\nКОД НЕ ЗАПУСКАЛСЯ: линтер и типы не видят поведения. "
                f"Прогони его в песочнице одним вызовом: "
                f"sandbox_test('{path}') — запустит на 15 с без "
                "подтверждений, настоящие файлы не тронет; игра без окна "
                "(pygame рисует в память). Не сдавай человеку "
                "непроверенное.")

    def _web_troubles(self, path: Path) -> list[str]:

        suffix = path.suffix.lower()
        if suffix not in ({".html", ".htm", ".css"} | PROSE_SUFFIXES
                          | set(PARSERS)):
            return []

        parser = PARSERS.get(suffix)
        if parser is not None:
            broken = parser(path)
            if broken:
                return [f"разбор: {broken}"]
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as error:
            return [f"файл не прочитался: {error}"]
        if suffix in PROSE_SUFFIXES:
            if not self.ru:
                return []

            from .prose import check_prose
            troubles = [f"текст: {t}" for t in check_prose(text)]
            troubles += self._spelling_notes(text)
            return troubles
        from .web import check_css, check_html
        found = check_css(text) if suffix == ".css" else check_html(text)
        troubles = [f"разметка: {t}" for t in found]

        if suffix in (".html", ".htm"):
            if not self.ru:
                return troubles + self._script_troubles(text)
            from .prose import check_prose
            from .web import visible_text
            visible = visible_text(text)
            troubles += [f"текст: {t}" for t in check_prose(visible)]
            troubles += self._spelling_notes(visible)
            troubles += self._script_troubles(text)
        return troubles

    def _spelling_notes(self, text: str) -> list[str]:

        from .spell import unknown

        found = unknown(text)
        if not found:
            return []
        return [f"текст: незнакомые слова — {', '.join(found[:8])}"
                + ("…" if len(found) > 8 else "")
                + ". Проверь написание. Если это верные термины, оставь их и продолжай."]

    def _script_troubles(self, text: str) -> list[str]:

        blocks = [b for b in SCRIPT_BLOCK.findall(text) if b.strip()]
        if not blocks:
            return []
        body = "\n".join(blocks)
        with tempfile.TemporaryDirectory() as home:
            folder = Path(home)
            script = folder / "страница.js"
            script.write_text(body, encoding="utf-8")
            if shutil.which("node"):
                ok, out = self._run(["node", "--check", str(script)], folder)
                if not ok:
                    return [f"сценарий: {out.strip()[:400]}"]
            if not shutil.which("eslint"):
                return []
            shutil.copy(ESLINT_CONFIG, folder / "eslint.config.mjs")
            ok, out = self._run(["eslint", script.name], folder)
            if "no longer part of core" in out or "Oops" in out:
                return [f"сценарий: линтер НЕ ЗАПУСТИЛСЯ — {out.strip()[:200]}"]
            found = [line.strip() for line in out.splitlines()
                     if re.match(r"\s*\d+:\d+\s+error", line)]
            if not ok and not found:
                return [f"сценарий: ESLint — {out.strip()[:200]}"]
            return [f"сценарий: {line}" for line in found[:8]]

    def _narrow(self, cmd: list[str]) -> list[str]:
        """Limit write-time lint to errors. The explicit verify_code check includes style."""

        if not cmd or cmd[0] != "ruff":
            return cmd

        extra = [] if "--no-cache" in cmd else ["--no-cache"]
        return [*cmd, "--select", "E9,F63,F7,F82,F811,F502,F522,F524",
                *extra, "--quiet"]

    @tool("Proofread text without changing meaning, numbers, code, links or line structure.",
          risk=Risk.SAFE)
    def proofread(self, text: str) -> str:

        from .proofread import accept, prepare

        app = getattr(self, "app", None)
        if app is None:
            return text
        ok, _ = app.llm.health()
        if not ok:
            self.log.info("вычитка пропущена: модель недоступна")
            return text
        try:
            answer = app.llm.chat(prepare(text, self.locale), preset="exact",
                                  max_tokens=len(text) // 2 + 400,
                                  timeout=180)
        except Exception as error:                       # noqa: BLE001
            self.log.warning("вычитка не удалась: %s", error)
            return text

        fixed = str(getattr(answer, "content", "") or "").strip()
        good, why = accept(text, fixed)
        if not good:

            self.log.info("вычитка отклонена: %s", why)
            return text
        self.log.info("вычитка принята: %d знаков", len(fixed))
        return fixed

    def _polish_text(self, text: str, where: str) -> tuple[str, list[str]]:

        if not self.ru:
            return text, []
        from .prose import polish
        from .spell import fix_spelling

        fixed, troubles = polish(text)
        fixed, doubtful = fix_spelling(fixed)
        grammar = self._grammar_notes(fixed)
        if troubles or doubtful or grammar:
            self.log.info(
                "проза (%s): %s", where,
                " | ".join([*(t[:80] for t in troubles[:4]),
                            *(d[:60] for d in doubtful[:4]),
                            *(g[:70] for g in grammar[:3])]))
        return fixed, troubles + grammar

    def _grammar_notes(self, text: str) -> list[str]:

        if not self.grammar_check:
            return []
        from .grammar import Grammar, report

        if self._grammar is None:
            self._grammar = Grammar()
            threading.Thread(target=self._grammar.ensure, daemon=True,
                             name="grammar-warm").start()
            return []
        if not self._grammar.alive():
            return []
        found = self._grammar.check(text)
        self._grammar.reap_if_idle()
        return [f"грамматика: {line}" for line in report(found)]

    @hook("message.out", priority=60)
    def polish_outgoing(self, ev) -> None:

        if not self.enabled or not self.polish_reply:
            return
        text = str(ev.get("text") or "")
        if not text:
            return

        if text == self._polished_reply:
            return
        fixed, _notes = self._polish_text(text, "исходящее")
        if fixed != text:
            ev.data["text"] = fixed

    @hook("turn.end", priority=60)
    def polish_answer(self, ev) -> None:

        turn = ev.get("turn")
        if not self.enabled or not self.polish_reply or turn is None:
            return
        text = getattr(turn, "text", "")
        if not text:
            return
        fixed, notes = self._polish_text(text, "ответ")
        self._polished_reply = fixed
        if fixed != text:
            turn.text = fixed
        if notes:
            self._remember_troubles(ev, notes)

    def _remember_troubles(self, ev, troubles: list[str]) -> None:

        worth = [t for t in troubles
                 if "съехала" in t or "кириллиц" in t or "латиниц" in t
                 or t.startswith(("употребление", "ритм:"))]

        worth += [t for t in troubles if t.startswith("грамматика")][:2]

        bureau = [t for t in troubles if t.startswith("канцелярит")]
        if len(bureau) >= 3:
            worth.append(bureau[0] + f" (и ещё {len(bureau) - 1} там же — "
                                     f"проверь регистр ответа)")
        if worth:
            self._last_troubles[str(ev.get("scope") or "")] = worth[:3]

    @hook("prompt.build", priority=60)
    def tell_about_troubles(self, ev) -> None:

        if ev.get("warm"):
            return
        troubles = self._last_troubles.pop(str(ev.get("scope") or ""), None)
        if not troubles:
            return

        ev.data.setdefault("tail", []).append(
            "## Проверка прошлого ответа\n"
            "В прошлом ответе нашлось вот что. Не оправдывайся и не "
            "упоминай это вслух — просто не повтори:\n"
            + "\n".join(f"- {t}" for t in troubles))

    def _note_recent(self, path: Path, state: str, trouble: str) -> None:
        """Remember the last check result per file for the panel."""
        self.recent = [r for r in self.recent if r["path"] != str(path)]
        self.recent.append({"at": time.time(), "path": str(path),
                            "name": path.name, "state": state,
                            "trouble": trouble[:200]})
        del self.recent[:-12]

    def _gate_count(self, key: str) -> None:
        today = time.strftime("%Y-%m-%d")
        if self.gate_day.get("day") != today:
            self.gate_day = {"day": today, "returns": 0, "red_out": 0}
        count = self.gate_day.get(key, 0)
        self.gate_day[key] = (count if isinstance(count, int) else 0) + 1

    def code_watch(self) -> dict:
        """Collect file verification status for the panel."""
        today = time.strftime("%Y-%m-%d")
        day = self.gate_day if self.gate_day.get("day") == today else {
            "day": today, "returns": 0, "red_out": 0}
        return {"recent": list(reversed(self.recent)),
                "returns": day["returns"], "red_out": day["red_out"],
                "strict": self.enabled and self.autocheck}

    @hook("turn.finishing", priority=50)
    def hold_the_answer(self, ev) -> None:

        if not self.enabled:
            return
        session = str(ev.get("session") or "")

        checked = self.touched & self.verified
        if checked:
            ev.data["verified"] = [str(path) for path in sorted(checked)]
        red = self._red.get(session) or {}
        if not red:
            return
        for path in list(red):
            if not path.exists():
                red.pop(path, None)
                continue
            self._check_now(ev, path)
        red = self._red.get(session) or {}
        used = self._retries.get(session, 0)
        if not red or used >= FINISH_RETRIES:
            return
        self._retries[session] = used + 1
        self._gate_count("returns")
        lines = []
        for path, troubles in red.items():
            lines.append(f"{path}:")
            lines += [f"  {t[:500]}" for t in troubles[:3]]
        before = str(ev.data.get("demand") or "")
        ev.data["demand"] = (before + "\n\n" if before else "") + (
            "Ответ не отправлен: в файлах, которые ты изменила в этом ходе, "
            "осталась ошибка.\n" + "\n".join(lines) + "\n"
            "Почини и перепроверь (verify_code). Если починить не выходит — "
            "так и скажи человеку, с причиной, без «готово».")
        self.log.info("ответ возвращён на доработку (%d/%d): %s", used + 1,
                      FINISH_RETRIES, ", ".join(p.name for p in red))

    @hook("turn.end", priority=70)
    def gate(self, ev) -> None:
        """Report code changes that have not been checked."""
        turn = ev.get("turn")
        session = str(ev.get("session") or "")
        unverified = {p for p in self.touched if p not in self.verified}
        red = self._red.pop(session, {}) if session else {}
        self._retries.pop(session, None)
        self.touched.clear()
        self.verified.clear()
        if not self.enabled or turn is None:
            return
        warnings: list[str] = []
        if red:
            names = ", ".join(sorted(p.name for p in red))
            warnings.append(f"⚠ В изменённых файлах осталась ошибка ({names}) — "
                         f"это не готово.")
            self.log.warning("ворота: ответ ушёл с красным — %s", names)
            self._gate_count("red_out")
        rest = unverified - set(red)
        if rest:
            names = ", ".join(sorted(p.name for p in rest))
            warnings.append(f"⚠ Для изменённых файлов ({names}) нет подтверждения отдельной проверки "
                            "в verify. Проектные проверки учитываются отдельно.")
            self.log.info("ворота: непроверенные правки — %s", names)
        text = str(getattr(turn, "text", "") or "")
        if warnings and text:
            turn.text = text + "\n\n<i>" + "\n".join(warnings) + "</i>"

    @tool("Check which verification tools and dependencies are available.")
    def verify_ready(self) -> str:

        lines = ["Цепочка проверок. Ярусы — по цене, не для красоты:", "",
                 "  1 разбор и синтаксис — мгновенно, после каждой записи",
                 "  2 линтеры и текст — секунды, после каждой записи",
                 "  3 типы и тесты — минуты, только по явному вызову",
                 "    (минута в каждом write_file превратит работу в "
                 "ожидание)", ""]
        project = Path.cwd()
        for suffix in (".py", ".sh", ".js", ".ts", ".html", ".css",
                       ".json", ".toml", ".md"):
            names = []
            if suffix in PARSERS:
                names.append("разбор")
            if suffix in (".html", ".htm", ".css"):
                names.append("разметка")
            if suffix in (".html", ".htm"):
                names.append("сценарий" + (
                    "" if shutil.which("eslint")
                    else " (нет: eslint, только синтаксис через node)"))
            if suffix in PROSE_SUFFIXES or suffix in (".html", ".htm"):
                names.append("текст")
            for step in self._ladder(Path(f"образец{suffix}"), project,
                                     tests=True):
                if step.name == "проверка" and step.skipped:
                    continue
                names.append(step.name + (f" (нет: {step.skipped})"
                                          if step.skipped else ""))
            lines.append(f"  {suffix:<6} " +
                         (" · ".join(names) if names else "нечем проверять"))
        gaps = missing_tools()
        lines.append("")
        if gaps:
            lines.append("НЕ ХВАТАЕТ, эти ступени будут пропускаться:")
            lines += [f"  — {g}" for g in gaps]
            lines += ["", "Пропущенная ступень — не пройденная ступень. "
                          "Отчёт скажет «пропущено», и это легко принять "
                          "за «всё хорошо»."]
        else:
            lines.append("Обязательные инструменты на месте. Необязательные "
                         "пропуски видны в списке выше — «Все на месте» без "
                         "оговорки противоречило бы ему.")
        lines.append(f"Автопроверка после записи: "
                     f"{'включена' if self.autocheck else 'ВЫКЛЮЧЕНА'}. "
                     f"Полировка ответа: "
                     f"{'включена' if self.polish_reply else 'ВЫКЛЮЧЕНА'}. "
                     f"Грамматика: "
                     f"{'включена' if self.grammar_check else 'выключена'}.")
        return "\n".join(lines)

    @tool("Run available checks on a path and optional tests. Report failures or missing checks "
          "directly.",
          core=True)
    def verify_code(self, path: str = ".", tests: bool = True) -> str:
        target = Path(path).expanduser().resolve()
        self.verified.discard(target)
        report = Report(path=str(target), passed=False)
        self.last_report = report
        if not target.exists():
            error = f"ОШИБКА: нет {target}"
            report.steps.append(Step("файл", [], output=error))
            return error
        project = target if target.is_dir() else self._project_of(target)

        for step in self._ladder(target, project, tests):
            if step.skipped:
                report.steps.append(step)
                continue
            run = self._run_tests if step.name == "тесты" else self._run
            step.ok, step.output = run(step.cmd, cwd=project)
            report.steps.append(step)
            if not step.ok:
                break

        if target.is_file():
            web = self._web_troubles(target)
            if web:
                report.steps.append(Step("разметка", [], ok=False,
                                         output="\n".join(web)))
            elif self._checks_text(target):
                report.steps.append(Step("разметка", [], ok=True,
                                         output="механических поломок нет"))

        attempted = [step for step in report.steps if not step.skipped]
        report.passed = bool(attempted) and all(step.ok for step in attempted)
        directory = target.is_dir()

        def covered(path: Path) -> bool:
            return (path == target or (directory and path.suffix == ".py"
                    and target in path.parents and path.is_file()))

        if report.passed:
            self.verified.add(target)
            self.verified.update(path for path in self.touched if covered(path))
            for marks in self._red.values():
                for hit in list(marks):
                    if covered(hit):
                        marks.pop(hit, None)
        elif directory:
            self.verified.difference_update({path for path in self.verified if covered(path)})
        return report.text()

    def review_changes(self, diff: str) -> dict:
        from .review import structured
        return structured(getattr(self.app, 'llm', None), diff, locale=self.locale)

    @tool("Review code against the goal and constraints. Include check results and failures. "
          "Prioritize reproducible defects and their locations.", risk=Risk.SAFE)
    def code_review(self, path: str = ".", focus: str = "", goal: str = "",
                    constraints: str = "", checks: str = "", failures: str = "") -> str:
        from . import review
        target = Path(path).expanduser().resolve()
        if not target.exists():
            return f"ОШИБКА: нет {target}"
        project = target if target.is_dir() else self._project_of(target)
        diff = review.diff_of(target, project)
        if not diff.strip():
            return "Изменений против HEAD нет — ревьюить нечего."
        llm = getattr(self.app, "llm", None) if self.app is not None else None
        if llm is None:
            return "Модель недоступна — ревью не сделать."
        try:
            found = review.ask(llm, diff, review.context_of(target), focus,
                               goal=goal, constraints=constraints,
                               checks=checks, failures=failures, locale=self.locale)
        except Exception as fault:                       # noqa: BLE001
            self.log.warning("verify: ревью сорвалось: %s", fault)
            return f"Ревью сорвалось: {fault}"
        return f"РЕВЬЮ ({target.name}):\n{found or 'ответа нет'}"

    def _ladder(self, target: Path, project: Path, tests: bool) -> list[Step]:
        """Run inexpensive checks before costly checks."""
        steps: list[Step] = []
        suffix = target.suffix.lower()

        if suffix == ".py" or (target.is_dir() and any(project.rglob("*.py"))):
            files = [str(target)] if target.is_file() else []
            steps.append(Step("синтаксис",
                              ["python3", "-m", "py_compile", *files]
                              if files else ["python3", "-m", "compileall",
                                             "-q", "-q", str(project)]))
            if shutil.which("ruff"):

                lint = ["ruff", "check", str(target),
                        "--output-format", "concise"]
                if not self._ruff_configured(project):

                    lint += ["--config", str(RUFF_DEFAULT), "--no-cache"]
                steps.append(Step("линтер", lint))
            else:
                steps.append(Step("линтер", [], skipped="ruff не установлен"))

            if shutil.which("mypy") and self._mypy_configured(project):
                if not target.is_dir():

                    steps.append(Step("типы", ["mypy", str(target),
                                               "--no-incremental"]))
                else:
                    steps.append(Step("типы", [], skipped=(
                        "по каталогу шумно: накопленный долг типов чинится "
                        "отдельной задачей, а не походя")))
            elif shutil.which("mypy") and not target.is_dir():

                steps.append(Step("типы", ["mypy", str(target),
                                           "--config-file", str(MYPY_DEFAULT)]))
            else:
                steps.append(Step("типы", [], skipped=(
                    "mypy не установлен" if not shutil.which("mypy")
                    else "нет настройки [tool.mypy] или mypy.ini")))
            if tests:
                test_step = self._tests_step(target, project)
                if test_step is not None:
                    steps.append(test_step)
        elif suffix == ".sh":
            if shutil.which("bash"):
                steps.append(Step("синтаксис", ["bash", "-n", str(target)]))

            if shutil.which("shellcheck"):
                steps.append(Step("линтер", ["shellcheck", str(target)]))
            else:
                steps.append(Step("линтер", [],
                                  skipped="shellcheck не установлен"))
        elif suffix in (".js", ".ts", ".jsx", ".tsx"):
            if shutil.which("node") and suffix == ".js":
                steps.append(Step("синтаксис", ["node", "--check", str(target)]))
            elif suffix == ".js":
                steps.append(Step("синтаксис", [], skipped="node не установлен"))
            else:
                steps.append(Step("синтаксис", [],
                                  skipped=f"нечем разбирать {suffix} без сборки"))
            if (project / "package.json").exists() and shutil.which("npx"):
                steps.append(Step("линтер", ["npx", "--no-install", "eslint",
                                             str(target)]))
            else:
                steps.append(Step("линтер", [],
                                  skipped="eslint не настроен (нет package.json)"))
        elif suffix == ".rs" and shutil.which("cargo"):
            steps.append(Step("сборка", ["cargo", "check", "--quiet"]))
        elif suffix == ".go" and shutil.which("go"):
            steps.append(Step("сборка", ["go", "build", "./..."]))

        if not steps:

            handled = ({".html", ".htm", ".css"} | PROSE_SUFFIXES
                       | set(PARSERS))
            if suffix not in handled:
                steps.append(Step("проверка", [],
                                  skipped=f"нечем проверять {suffix or 'каталог'}"))
        return steps

    @staticmethod
    def _mypy_configured(project: Path) -> bool:

        if (project / "mypy.ini").exists() or (project / ".mypy.ini").exists():
            return True
        pyproject = project / "pyproject.toml"
        if not pyproject.is_file():
            return False
        try:
            with pyproject.open("rb") as handle:
                return "mypy" in (tomllib.load(handle).get("tool") or {})
        except (OSError, tomllib.TOMLDecodeError):
            return False

    @staticmethod
    def _ruff_configured(project: Path) -> bool:
        """Detect project-specific Ruff settings."""
        if (project / "ruff.toml").is_file() or (project / ".ruff.toml").is_file():
            return True
        pyproject = project / "pyproject.toml"
        if not pyproject.is_file():
            return False
        try:
            with pyproject.open("rb") as handle:
                return "ruff" in (tomllib.load(handle).get("tool") or {})
        except (OSError, tomllib.TOMLDecodeError):
            return False

    @staticmethod
    def _has_tests(project: Path) -> bool:
        return any((project / name).exists() for name in ("tests", "test")) or \
            any(project.glob("test_*.py"))

    RELATED_MAX = 8

    BIG_SUITE = 60

    def _tests_step(self, target: Path, project: Path) -> Step | None:

        if not self._has_tests(project):
            return None
        if target.is_dir():
            return Step("тесты", ["python3", "-m", "pytest", "-x", "-q",
                                  "-p", "no:cacheprovider"]) \
                if shutil.which("pytest") or _has_pytest() else None
        related = self._related_tests(target, project)
        if not related:
            if len(self._test_files(project)) > self.BIG_SUITE:
                return Step("тесты", [], skipped=(
                    "связанных тестов не нашла; полный прогон — "
                    "verify_code по каталогу, осознанно"))
            return Step("тесты", ["python3", "-m", "pytest", "-x", "-q",
                                  "-p", "no:cacheprovider"])
        args = [f"script:{f}" if self._script_test(f) else str(f)
                for f in related]
        return Step("тесты", ["python3", "-c", _RUNNER, *args])

    @staticmethod
    def _test_files(project: Path) -> list[Path]:
        skip = {".git", "node_modules", "__pycache__", ".venv", "venv"}
        return [f for f in project.rglob("test_*.py")
                if not skip & set(f.parts)]

    def _related_tests(self, target: Path, project: Path) -> list[Path]:
        """Locate tests referencing the edited module by name."""
        if target.name.startswith("test_"):
            return [target]
        stem = target.stem
        if stem in ("__init__", "plugin"):
            stem = target.parent.name
        word = re.compile(rf"(?<![\w]){re.escape(stem)}(?![\w])")
        found: list[Path] = []
        for test in sorted(self._test_files(project),
                           key=lambda f: -f.stat().st_mtime):
            try:
                text = test.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if word.search(text):
                found.append(test)
            if len(found) >= self.RELATED_MAX:
                break
        return found

    @staticmethod
    def _script_test(file: Path) -> bool:
        """Identify a standalone test script with its own entry point."""
        try:
            text = file.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return False
        return "def main(" in text and "__main__" in text

    @staticmethod
    def _project_of(file: Path) -> Path:
        """Locate the project root by its build metadata."""
        markers = ("pyproject.toml", "setup.py", "package.json", "Cargo.toml",
                   "go.mod", ".git")
        for parent in [file.parent, *file.parents]:
            if any((parent / m).exists() for m in markers):
                return parent
        return file.parent

    def _run_tests(self, cmd: list[str], cwd: Path,
                   timeout: float = 0.0) -> tuple[bool, str]:

        jail = None
        app = getattr(self, "app", None)
        if app is not None:
            entry = getattr(getattr(app, "registry", None),
                            "plugins", {}).get("sandbox")
            jail = entry.instance if entry else None
        if jail is None:
            return False, "Тесты не запускались. Плагин песочницы не загружен."
        try:
            result = jail.jailed_tests(cmd, cwd, timeout or self.timeout)
        except OSError as error:
            return False, f"Не удалось запустить тесты в песочнице. {error}"
        if result is None:
            return False, ("Тесты не запускались. Песочница недоступна или каталог "
                           "не разрешён. Проверь bubblewrap и путь к проекту.")
        return result

    def _run(self, cmd: list[str], cwd: Path,
             timeout: float = 0.0) -> tuple[bool, str]:
        limit = timeout or self.timeout
        deadline = _CHECK_UNTIL.get()
        if deadline is not None:
            limit = min(limit, deadline - time.monotonic())
            if limit <= 0:
                return False, "истекло время автопроверки. Вызови verify_code."
        try:
            r = subprocess.run(cmd, cwd=str(cwd), capture_output=True,
                               text=True, timeout=limit, errors="replace")
        except subprocess.TimeoutExpired:
            return False, f"не уложилось в {int(limit)} с"
        except OSError as e:
            return False, f"не запустилось: {e}"
        out = (r.stdout + r.stderr).strip()
        return r.returncode == 0, out or "(без вывода)"

from .language import Verify as Language


class PublicVerify(VerifyPlugin, Language):
    def setup(self, ctx):
        VerifyPlugin.setup(self, ctx)
        Language.setup(self, ctx)
        self.locale = ctx.cfg.locale
        self.polish_reply = self.ru and self.polish_reply
        self.grammar_check = self.ru and self.grammar_check
