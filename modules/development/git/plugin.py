"""Inspect Git status and changes and route commits through approval."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from ely.kernel import Context, Manifest, Plugin, Risk, tool

CODE_SUFFIXES = {".py", ".js", ".ts", ".jsx", ".tsx", ".go", ".rs", ".sh",
                 ".c", ".cpp", ".h", ".java", ".rb", ".php", ".sql"}

SMELLS = [
    (re.compile(r"^\+.*\b(print|console\.log|dbg!|println!)\s*\(", re.M),
     "отладочная печать"),
    (re.compile(r"^\+.*\b(TODO|FIXME|XXX|HACK)\b", re.M), "недоделка в коде"),
    (re.compile(r"^\+.*except\s*:\s*(pass|\.\.\.)", re.M),
     "проглоченное исключение"),
    (re.compile(r"^\+.*(sk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{16,}|"
                r"(?i:password|api[_-]?key|secret)\s*[:=]\s*[\"'][^\"']{6,})", re.M),
     "похоже на секрет в открытом виде"),
    (re.compile(r"^\+.*\b(import pdb|breakpoint\(\)|debugger;)", re.M),
     "забытая точка останова"),
    (re.compile(r"^\+\s*#\s*(type:\s*ignore|noqa)\b", re.M),
     "заглушен линтер или проверка типов"),
]

class GitPlugin(Plugin):
    manifest = Manifest(name="git", version="0.1.0",
                        provides=["tool:git_status", "tool:git_review"])

    def setup(self, ctx: Context) -> None:
        self.ctx = ctx
        self.log = ctx.log
        self.app = None
        self.default_repo = str(ctx.cfg.paths.workdir)

    def health(self) -> tuple[bool, str]:
        ok, out = self._run(["git", "--version"], self.default_repo)
        return ok, out.strip() if ok else "git не найден"

    @tool("Inspect repository status and local modifications before changing files.")
    def git_status(self, repo: str = "") -> str:
        repo = self._repo(repo)
        ok, out = self._run(["git", "status", "--short", "--branch"], repo)
        if not ok:
            return f"ОШИБКА: {out}"
        if len(out.strip().splitlines()) <= 1:
            return f"{out.strip()}\nЧисто, изменений нет."

        _ok, ahead = self._run(["git", "log", "--oneline", "-3"], repo)
        return f"{out.strip()}\n\nПоследние коммиты:\n{ahead.strip()}"

    @tool("Read the working or staged diff. Optionally restrict it to a path and character budget.")
    def git_diff(self, repo: str = "", path: str = "", staged: bool = False,
                 max_chars: int = 6000) -> str:
        repo = self._repo(repo)
        cmd = ["git", "diff"] + (["--staged"] if staged else [])
        if path:
            cmd += ["--", path]
        ok, out = self._run(cmd, repo)
        if not ok:
            return f"ОШИБКА: {out}"
        if not out.strip():
            return "изменений нет"
        if len(out) > max_chars:
            stat_ok, stat = self._run(cmd[:2] + ["--stat"] + cmd[2:], repo)
            return (f"диф большой ({len(out)} символов), вот сводка:\n"
                    f"{stat.strip()}\n\nСмотри по файлам: "
                    f"git_diff(path='имя файла')")
        return out

    @tool("Review working or staged changes and identify concrete regressions.")
    def git_review(self, repo: str = "", staged: bool = True) -> str:
        repo = self._repo(repo)
        cmd = ["git", "diff"] + (["--staged"] if staged else [])
        ok, diff = self._run(cmd, repo)
        if not ok:
            return f"ОШИБКА: {diff}"
        if not diff.strip():
            where = "в индексе" if staged else "в рабочем каталоге"
            return f"{where} изменений нет"

        _, stat = self._run(cmd + ["--stat"], repo)
        files = self._changed_files(repo, staged)
        lines = ["Разбор изменений:", stat.strip(), ""]

        found = [name for rx, name in SMELLS if rx.search(diff)]
        if found:
            lines.append("Стоит посмотреть:")
            lines += [f"  ⚠ {name}" for name in dict.fromkeys(found)]
        else:
            lines.append("Подозрительного в дифе не видно.")

        added = len([1 for ln in diff.splitlines() if ln.startswith("+")])
        removed = len([1 for ln in diff.splitlines() if ln.startswith("-")])
        if added > 400:
            lines.append(f"  ⚠ диф крупный (+{added}/−{removed}): такой тяжело "
                         f"проверить целиком, лучше разбить на коммиты")

        code = [f for f in files if Path(f).suffix.lower() in CODE_SUFFIXES]
        if code:
            lines.append("")
            lines.append(self._verify(repo, code))
        else:
            lines.append("\nКода среди изменений нет, проверять нечего.")
        return "\n".join(lines)

    def _verify(self, repo: str, files: list[str]) -> str:
        entry = self.app.registry.plugins.get("verify") if self.app else None
        verify = entry.instance if entry else None
        if verify is None:
            return "Плагин проверки не загружен — прогони тесты вручную."
        reports = []
        for name in files[:5]:
            path = Path(repo) / name
            if path.exists():
                reports.append(verify.verify_code(str(path), tests=False))
        if len(files) > 5:
            reports.append(f"(проверено 5 файлов из {len(files)})")
        return "\n".join(reports) if reports else "Файлы не найдены на диске."

    @tool("Commit authorized changes with a descriptive message. Review staged files first. Avoid "
          "add_all when unrelated edits exist.", risk=Risk.DANGER)
    def git_commit(self, message: str, repo: str = "",
                   add_all: bool = False) -> str:
        repo = self._repo(repo)
        if len(message.strip()) < 12:
            return ("сообщение слишком короткое. Через месяц по нему должно "
                    "быть понятно, что и зачем менялось")

        if add_all:
            ok, out = self._run(["git", "add", "-A"], repo)
            if not ok:
                return f"ОШИБКА git add: {out}"

        files = self._changed_files(repo, staged=True)
        if not files:
            return ("в индексе пусто. Добавь файлы через "
                    "git_commit(add_all=true) или git add в терминале")

        code = [f for f in files if Path(f).suffix.lower() in CODE_SUFFIXES]
        if code:
            entry = self.app.registry.plugins.get("verify") if self.app else None
            verify = entry.instance if entry else None
            if verify is not None:
                bad = []
                for name in code[:5]:
                    path = Path(repo) / name
                    if not path.exists():
                        continue
                    report = verify.verify_code(str(path), tests=False)
                    if "✗" in report:
                        bad.append(report)
                if bad:
                    return ("КОММИТ НЕ СДЕЛАН: проверка красная.\n\n"
                            + "\n".join(bad)
                            + "\n\nСначала почини, потом коммить. "
                              "Не обходи это — сломанный код в истории "
                              "стоит дороже, чем лишние пять минут.")

        ok, out = self._run(["git", "commit", "-m", message.strip()], repo)
        if not ok:
            return f"ОШИБКА git commit: {out}"
        return f"Закоммичено:\n{out.strip()}"

    @tool("Show recent commits in a repository or for a selected path.")
    def git_log(self, repo: str = "", limit: int = 10, path: str = "") -> str:
        repo = self._repo(repo)
        cmd = ["git", "log", f"-{max(1, min(limit, 50))}",
               "--pretty=format:%h %ad %an: %s", "--date=short"]
        if path:
            cmd += ["--", path]
        ok, out = self._run(cmd, repo)
        return out.strip() if ok else f"ОШИБКА: {out}"

    def _changed_files(self, repo: str, staged: bool) -> list[str]:
        cmd = ["git", "diff", "--name-only"] + (["--staged"] if staged else [])
        ok, out = self._run(cmd, repo)
        return [line.strip() for line in out.splitlines() if line.strip()] if ok else []

    def _repo(self, repo: str) -> str:
        return str(Path(repo or self.default_repo).expanduser())

    @staticmethod
    def _run(cmd: list[str], cwd: str) -> tuple[bool, str]:
        try:
            r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                               timeout=120, errors="replace")
        except subprocess.TimeoutExpired:
            return False, "git не ответил за 120 с"
        except OSError as e:
            return False, str(e)
        return r.returncode == 0, (r.stdout + r.stderr)
