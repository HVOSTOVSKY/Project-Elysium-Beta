'Elysium'
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from pathlib import Path

EXPERIMENT = (
    '[Служебно: {why}. Conduct a small experiment in an isolated sandbox with its own '
    'directory, no network and no modifications to real files. {idea}Write a short program, run'
    ' sandbox_run, inspect the result and adjust as needed. Use at most four runs. For '
    'inspiration, consider recent topics ({topics}{pulse}) or a hypothesis about your voice, '
    'memory or reasoning. Avoid repeating these experiments: {recent}. Start with “Опыт: <short'
    ' title>”. Explain the question, results and implications in two to four sentences. Keep '
    'code in the log only.]'
)

class Lab:
    def __init__(self, home: Path):
        self.dir = Path(home) / "lab"
        self._lock = threading.RLock()

    def _rows(self, name: str) -> list[dict]:
        path = self.dir / name
        if not path.is_file():
            return []
        rows = []
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                got = json.loads(line)
            except ValueError:
                continue
            if isinstance(got, dict):
                rows.append(got)
        return rows

    def experiments(self, limit: int = 40) -> list[dict]:
        return list(reversed(self._rows("experiments.jsonl")[-limit:]))

    def recent_titles(self, n: int = 6) -> str:
        titles = [e.get("title", "") for e in self.experiments(n) if e.get("title")]
        return "; ".join(titles) or "их ещё не было"

    def runs_between(self, start: float, end: float, scope: str = "") -> list[dict]:
        return [r for r in self._rows("runs.jsonl")
                if start <= float(r.get("at") or 0) <= end and (not scope or r.get("scope") == scope)]

    def record(self, *, at: float, end: float, by: str, idea: str, text: str,
               session: str, scope: str = "will", intention_id: int | None = None,
               messages: list | None = None) -> dict:
        with self._lock:
            previous = next((e for e in self._rows("experiments.jsonl")
                             if e.get("session") == session and e.get("scope", "will") == scope), None)
            return previous or self._record(at=at, end=end, by=by, idea=idea, text=text,
                                           session=session, scope=scope, intention_id=intention_id,
                                           messages=messages)

    def _record(self, *, at, end, by, idea, text, session, scope, intention_id, messages) -> dict:
        """Extract an experience title and conclusions from a completed turn."""
        lines = [x.strip() for x in (text or "").strip().splitlines() if x.strip()]
        title, rest = "", lines
        if lines:
            m = re.match(r"^\**\s*Опыт\s*[:—-]\s*(.+?)\**$", lines[0])
            if m:
                title, rest = m.group(1).strip(" *«»\""), lines[1:]
        runs = self.runs_between(at, end, scope)
        ok = bool(runs) and runs[-1].get("rc") == 0
        proof = "sandbox" if ok else "missing"
        if messages is not None:
            calls = [m for m in messages if isinstance(m, dict) and m.get("role") == "tool"
                     and m.get("name") in ("sandbox_run", "execute_code", "shell")]
            last = calls[-1] if calls else {}
            content = str(last.get("content") or "")
            ok = ok and last.get("name") == "sandbox_run" and content.lstrip().startswith("[ок]")
            outside = last.get("name") in ("execute_code", "shell") and "[ок]" in content
            proof = "sandbox" if ok else ("outside" if outside else "missing")
        status = "observed" if ok else (
            "failed" if runs and isinstance(runs[-1].get("rc"), int) and runs[-1]["rc"] != 0 else "inconclusive")
        item = {"id": hashlib.sha256(f"{scope}:{session}".encode()).hexdigest()[:20],
                "scope": scope, "intention_id": intention_id, "status": status,
                "at": at, "end": end, "by": by, "idea": idea[:400],
                "title": (title or (idea[:60] if idea else "Опыт без названия"))[:120],
                "result": " ".join(rest)[:1500] or text[:1500], "session": session,
                "runs": runs[-6:], "ok": ok, "proof": proof}
        self.dir.mkdir(parents=True, exist_ok=True)
        with (self.dir / "experiments.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(item, ensure_ascii=False) + "\n")
        return item

def stamp() -> str:
    return time.strftime("%Y%m%d-%H%M%S")
