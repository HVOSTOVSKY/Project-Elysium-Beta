'Elysium'
from __future__ import annotations

import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from ely.kernel import Context, Manifest, Plugin, hook, tool
from ely.paths import profile_home

from .policy import diff_problems, tests_count
from .practice import PracticeMixin
from .store import Proposals
from .workspace import Workspace

OPEN_TOOLS = {"web_search", "web_fetch", "research", "kb_search", "kb_add", "skill_load", "skill_search",
              "project_map", "where_is", "code_impact", "code_deps", "tool_search", "recall", "memory_about",
              "note_to_self", "my_notes", "coding_practice"}
TOOLS = ["coding_practice", "selfdev_read", "selfdev_search", "selfdev_write", "selfdev_edit", "selfdev_test", "selfdev_check",
         "selfdev_diff", "skill_load", "research", "web_search", "web_fetch", "where_is", "project_map"]
AREAS = ("gm_new", "gm_improve", "plugin_improve", "skill")
IDEA = ("Ты Элиза. В свободное время ты улучшаешь себя и свою ведущую (ГМ) — маленькими проверяемыми шагами. "
        "Выбери ОДНО улучшение на основе того, что недавно узнала. Лучше всего — система ведущей: новая "
        "(plugins/gm/domains/<домен>/<имя>.py по контракту, см. plugins/gm/AGENTS.md) или улучшение существующей. Объём — до 200 строк вместе с "
        "тестом. Нельзя трогать возраст, ядро ely/, ворота качества и безопасности. Не повторяй отклонённое.")
WORK = (
    '[Служебно: Work only on branch {branch}. Idea: {title}. Reason: {why}. Plan: {plan}. Load '
    'self-improve{gm_skill} with skill_load first. Use only selfdev_* tools for the work. Never'
    ' modify the live installation. Read the contract and a related implementation with '
    'selfdev_read and selfdev_search. Use selfdev_write to add a failing test in '
    'plugins/gm/tests/ or tests/. Implement the change, run selfdev_test until green, run '
    'selfdev_check and review selfdev_diff yourself. Write code comments in English to explain '
    'decisions. Keep the final report labels exactly as follows: Итог: <what changed>, Почему: '
    '<evidence>, Проверено: <checks>.]'
)

def _slug(title: str) -> str:
    table = str.maketrans("абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
                          "abvgdeezziiklmnoprstufhccss-y-eua")
    return re.sub(r"[^a-z0-9]+", "-", title.lower().translate(table)).strip("-")[:32] or "idea"

class SelfDevPlugin(PracticeMixin, Plugin):
    manifest = Manifest(name="selfdev", version="0.1.0",
                        provides=["tool:coding_practice", "hook:tool.pre", *[f"tool:{t}" for t in TOOLS if t.startswith("selfdev_")]],
                        description="Мастерская улучшений: Элиза прокачивает себя и ведущую в своей ветке")

    def setup(self, ctx: Context) -> None:
        self.ctx, self.log = ctx, ctx.log
        self.app: Any = None
        raw = getattr(ctx.cfg, "selfdev", None) or {}
        self.enabled = bool(raw.get("enabled", True))
        self.repo = Path(str(raw.get("repo", str(profile_home() / "workspace")))).expanduser()
        self.home = Path(ctx.cfg.paths.home)
        self.store = Proposals(self.home)
        self.ws: Workspace | None = None
        self._busy = threading.Lock()
        self._last_failures = ""

    @hook("tool.pre", priority=3)
    def fence(self, ev) -> None:
        session = str(ev.get("session") or "")
        name = str(ev.get("tool") or "")
        if session.startswith("selfdev-") and not (name.startswith("selfdev_") or name in OPEN_TOOLS):
            ev.cancel(f"в мастерской улучшений «{name}» закрыт: пиши и читай код только через selfdev_* "
                      "(твоя ветка), учиться можно — research, web_search, skill_load.")

    def _need(self) -> Workspace:
        if self.ws is None:
            raise ValueError("мастерская улучшений не открыта — эти инструменты работают только в её сеансе")
        return self.ws

    @tool("Read a source file in the isolated improvement branch.")
    def selfdev_read(self, path: str) -> str:
        return self._need().read(path)

    @tool("Search the improvement branch for a pattern.")
    def selfdev_search(self, pattern: str, where: str = "") -> str:
        return self._need().search(pattern, where)

    @tool("Write a complete file in the improvement branch under plugins, tests or bundled_skills.", side_effects=True)
    def selfdev_write(self, path: str, content: str) -> str:
        return self._need().write(path, content)

    @tool("Apply one exact replacement in the improvement branch.", side_effects=True)
    def selfdev_edit(self, path: str, old: str, new: str) -> str:
        return self._need().edit(path, old, new)

    @tool("Run tests for the isolated improvement branch.",
          side_effects=True)
    def selfdev_test(self) -> str:
        got = self._need().tests(timeout=1800)
        return ("зелёное: " if got["ok"] else "КРАСНОЕ: ") + got["line"] + ("" if got["ok"] else "\n" + got["out"][-2500:])

    @tool("Check proposed improvements before requesting review.")
    def selfdev_check(self) -> str:
        got = self._need().lint()
        return "чисто" if got["ok"] else got["out"]

    @tool("Inspect the changes on the improvement branch.")
    def selfdev_diff(self) -> str:
        diff = self._need().diff()
        return diff[-12000:] or "изменений нет"

    def context(self) -> dict:
        will = getattr(self.app.registry.plugins.get("will"), "instance", None) if self.app else None
        notes = [n.get("text", "") for n in (getattr(will, "mood", {}) or {}).get("notes", [])][-8:]
        lessons: list[str] = []
        try:
            import json
            lessons = [f"{x.get('name')}: {x.get('how')}"[:200]
                       for x in json.loads((self.home / "gm_lessons.json").read_text(encoding="utf-8"))][-6:]
        except (OSError, ValueError, AttributeError):
            lessons = []

        gm = self.repo / "plugins/gm"
        systems = sorted({p.stem for pat in ("rules/*.py", "domains/*/*.py", "basis/*/*.py")
                          for p in gm.glob(pat) if not p.stem.startswith("_")})
        rejected = [f"{r['title']} — {r.get('reason', '')}" for r in self.store.list() if r.get("state") == "отклонено"][-6:]
        return {"learned": notes, "gm_lessons": lessons, "gm_systems": systems[:260], "rejected": rejected}

    def pick_idea(self, llm: Any, hint: str = "") -> dict:
        import json
        schema = {"type": "object", "additionalProperties": False,
                  "required": ["title", "area", "target", "why", "plan"],
                  "properties": {"title": {"type": "string", "maxLength": 80},
                                 "area": {"type": "string", "enum": list(AREAS)},
                                 "target": {"type": "string", "maxLength": 120},
                                 "why": {"type": "string", "maxLength": 400},
                                 "plan": {"type": "array", "minItems": 1, "maxItems": 6,
                                          "items": {"type": "string", "maxLength": 200}}}}
        ctx = json.dumps(self.context(), ensure_ascii=False)[:14000]
        got = llm.chat_json([{"role": "system", "content": IDEA + " Верни только JSON."},
                             {"role": "user", "content": (f"Хозяин подсказал направление: {hint.strip()[:400]}\n" if hint.strip() else "")
                              + "Что я знаю и что есть: " + ctx}],
                            schema, max_tokens=700, deadline=time.monotonic() + 180)
        if not isinstance(got, dict) or not got.get("title"):
            raise ValueError("идеи не вышло")
        return got

    def improve(self, idea: dict) -> dict:
        """Create a branch, run a session and checks, then return the proposal."""
        if not self._busy.acquire(blocking=False):
            raise ValueError("мастерская уже занята")
        try:
            if self.store.pending():
                raise ValueError("предыдущее предложение ещё ждёт решения хозяина")
            ws = Workspace.create(self.repo, self.home / "selfdev" / "wt", _slug(idea["title"]))
            self.ws = ws
            pid = ws.branch.removeprefix("eliza/")
            row = {"id": pid, "title": idea["title"], "area": idea.get("area", ""), "why": idea.get("why", ""),
                   "branch": ws.branch, "path": str(ws.path), "base": ws.base, "state": "в работе"}
            self.store.add(row)
            said = self._work(ws, idea, pid)
            return self._judge(ws, row, said)
        finally:
            self.ws = None
            self._busy.release()

    def _work(self, ws: Workspace, idea: dict, pid: str) -> str:
        gm_skill = ", gm-system-dev" if str(idea.get("area", "")).startswith("gm") else ""
        prompt = WORK.format(branch=ws.branch, title=idea["title"], why=idea.get("why", ""),
                             plan="; ".join(idea.get("plan") or []), gm_skill=gm_skill)
        agent = self.app.agent(session_id=f"selfdev-{pid}", scope="will", role="admin")
        self.app.bus.emit("tools.activate", names=TOOLS, scope="will")
        try:
            turn = agent.ask(prompt)
            self._last_failures = getattr(getattr(agent, "work", None), "prompt", lambda: "")()
            return str(getattr(turn, "text", "") or "")
        finally:
            close = getattr(agent, "close", None)
            if callable(close):
                close()

    def _tests_in(self, ws: Workspace, ref: str | None) -> dict[str, int]:
        out = {}
        for f in ws.changed():
            if "/tests/" in f or f.startswith("tests/"):
                if ref:
                    got = subprocess.run(["git", "show", f"{ref}:{f}"], cwd=ws.path, capture_output=True, text=True)
                    out[f] = tests_count(got.stdout) if got.returncode == 0 else 0
                else:
                    path = ws.path / f
                    out[f] = tests_count(path.read_text(encoding="utf-8")) if path.is_file() else 0
        return out

    def _judge(self, ws: Workspace, row: dict, said: str) -> dict:
        diff = ws.diff()
        if not diff.strip():
            ws.remove()
            return self.store.add(dict(row, state="не вышло", reason="правок нет", said=said[-1500:]))
        problems = diff_problems(diff, self._tests_in(ws, ws.base), self._tests_in(ws, None))
        from ely.core.source_version import revision
        checked_revision = revision(ws.path)
        lint = ws.lint()
        tests = ws.tests()
        benchmarks = ws.benchmarks()
        benchmarks["ab"] = ws.ab_comparison(benchmarks.get("metrics", {}))
        from .review_gate import review_ok
        review = self._review(ws, row, f"{tests['line']}; ruff: {lint['out'][-500:]}; {benchmarks['line']}")
        if revision(ws.path) != checked_revision:
            problems.append('результат проверок устарел: исходники изменились')
        stat = subprocess.run(["git", "diff", "--stat", ws.base], cwd=ws.path, capture_output=True, text=True).stdout
        row = dict(row, said=said[-2000:], stat=stat[-1500:], lint=lint["out"][-1500:], tests=tests["line"],
                   review=review, problems=problems, benchmarks=benchmarks)
        critical = not review_ok(review)
        regression = benchmarks["ab"]["regressions"]
        if problems or not tests["ok"] or not lint["ok"] or not benchmarks["ok"] or critical or regression:
            why = "; ".join(problems) or ("тесты красные: " + tests["line"] if not tests["ok"]
                                           else "линтер" if not lint["ok"]
                                           else "бенчмарки: " + benchmarks["line"] if not benchmarks["ok"]
                                           else "ревью не пройдено" if critical
                                           else "регресс метрик: " + benchmarks["ab"]["summary"])
            ws.remove()
            return self.store.add(dict(row, state="не вышло", reason=why[:400]))
        checked_sha = ws.commit(f"Элиза: {row['title']}\n\n{self._line(said, 'Почему')}")
        saved = self.store.add(dict(row, state="ждёт", checked_sha=checked_sha, checked_revision=revision(ws.path)))
        self._announce(saved)
        return saved

    def _review(self, ws: Workspace, row: dict, checks: str) -> dict:
        entry = self.app.registry.plugins.get("verify") if self.app else None
        reviewer = getattr(getattr(entry, "instance", None), "review_changes", None)
        if not callable(reviewer):
            return {"complete": False, "findings": [], "reason": "ревьюер недоступен"}

        brief = (f"Цель: {row.get('title', '')}: {row.get('why', '')}\n"
                 "Сохрани контракт, возрастные ворота и существующее поведение.\n"
                 f"Проверки: {checks}\nПрошлые ошибки: {self._last_failures}\n")
        return reviewer(brief + ws.diff())

    @staticmethod
    def _line(text: str, key: str) -> str:
        m = re.search(rf"{key}:\s*(.+)", text or "")
        return m.group(1).strip()[:400] if m else ""

    def _announce(self, row: dict) -> None:
        tg = getattr(self.app.registry.plugins.get("telegram"), "instance", None) if self.app else None
        if tg is None or not hasattr(tg, "notify_owner"):
            return
        text = (f"🧠 Элиза предлагает улучшение: «{row['title']}»\n{self._line(row.get('said', ''), 'Итог')}\n"
                f"Почему: {self._line(row.get('said', ''), 'Почему') or row.get('why', '')}\n"
                f"Тесты: {row.get('tests', '')}\n"
                f"A/B: {row.get('benchmarks', {}).get('ab', {}).get('summary', 'метрики сохранены')}\n\n"
                f"Решить: /menu → ⋯ Ещё → 🧠 Улучшения (или в десктопе: Студия → Лаборатория).")
        tg.notify_owner(text[:3500])

    def _ws_of(self, row: dict) -> Workspace:
        return Workspace.open(Path(row["path"]), row["branch"], row["base"])

    def accept(self, pid: str) -> dict:
        row = self.store.get(pid)
        if row is None or row.get("state") != "ждёт":
            return {"ok": False, "error": "такого ждущего предложения нет"}
        ws = self._ws_of(row)
        from ely.core.source_version import revision
        if not row.get('checked_sha') or revision(ws.path) != row.get('checked_revision'):
            return {"ok": False, "error": "результат проверок устарел: предложение изменилось; нужна новая проверка"}
        got = ws.merge_into(self.repo, f"Элиза: {row['title']} (принято хозяином)\n\n{row.get('why', '')}", checked_sha=row['checked_sha'])
        if not got["ok"]:
            return got
        ws.remove()
        self.store.set_state(pid, "принято", sha=got["sha"])
        self._deploy(pid)
        return {"ok": True, "result": f"Принято и слито ({got['sha'][:8]}), выкатываю."}

    def _deploy(self, pid: str) -> None:
        """Run deployment separately because it restarts the daemon."""
        subprocess.Popen([sys.executable, "tools/deploy.py", "--label", f"eliza-{pid}"[:40], "--wait"],
                         cwd=self.repo, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

    def reject(self, pid: str, reason: str = "") -> dict:
        row = self.store.get(pid)
        if row is None or row.get("state") != "ждёт":
            return {"ok": False, "error": "такого ждущего предложения нет"}
        self._ws_of(row).remove()
        self.store.set_state(pid, "отклонено", reason=reason.strip()[:300] or "хозяин отклонил")
        return {"ok": True, "result": "Отклонено — ветка осталась в истории, копия убрана."}

    def diff_of(self, pid: str) -> str:
        row = self.store.get(pid)
        if row is None:
            raise ValueError("нет такого предложения")
        got = subprocess.run(["git", "diff", row["base"], row["branch"]], cwd=self.repo, capture_output=True, text=True)
        return got.stdout[-20000:] or "изменений нет"

    def start(self, hint: str = "") -> dict:

        if self.store.pending():
            return {"ok": False, "error": "предыдущее предложение ещё ждёт твоего решения"}
        if self._busy.locked():
            return {"ok": False, "error": "мастерская уже работает"}

        def run() -> None:
            try:
                idea = self.pick_idea(self.app.llm, hint)
                self.improve(idea)
            except Exception as fault:                   # noqa: BLE001 - The result remains visible in the suggestions list
                self.log.warning("selfdev: не вышло: %s", fault)
        threading.Thread(target=run, daemon=True, name="selfdev").start()
        return {"ok": True, "result": "Элиза ушла в мастерскую улучшений — предложение придёт сюда и в Telegram."}

    def panel(self) -> dict:
        return {"proposals": list(reversed(self.store.list()))[:20], "pending": self.store.pending()}

    def action(self, data: dict) -> dict:
        act, pid = str(data.get("action") or ""), str(data.get("id") or "")
        if act == "accept":
            return self.accept(pid)
        if act == "reject":
            return self.reject(pid, str(data.get("reason") or ""))
        if act == "diff":
            return {"diff": self.diff_of(pid)}
        if act == "start":
            return self.start(str(data.get("idea") or ""))
        return {"error": f"неизвестное действие «{act}»"}
