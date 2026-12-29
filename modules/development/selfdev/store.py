"""Store proposal states in $ELY_HOME/selfdev/proposals.json."""
from __future__ import annotations

import builtins
import json
import tempfile
import threading
import time
from pathlib import Path

_lock = threading.RLock()

class Proposals:
    def __init__(self, home: Path):
        self.path = Path(home) / "selfdev" / "proposals.json"

    def list(self) -> builtins.list[dict]:
        try:
            rows = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        if not isinstance(rows, list) or not all(isinstance(r, dict) and r.get("id") for r in rows):
            raise ValueError("Повреждён журнал предложений")
        return rows

    def _write(self, rows: builtins.list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self.path.parent) as temp:
            tmp = Path(temp) / self.path.name
            tmp.write_text(json.dumps(rows[-100:], ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self.path)

    def add(self, row: dict) -> dict:
        if not row.get("id"):
            raise ValueError("У предложения нет идентификатора")
        row = dict(row, created=row.get("created") or time.time())
        with _lock:
            self._write([r for r in self.list() if r.get("id") != row["id"]] + [row])
        return row

    def get(self, pid: str) -> dict | None:
        return next((r for r in self.list() if r.get("id") == pid), None)

    def set_state(self, pid: str, state: str, **extra) -> dict | None:
        with _lock:
            rows = self.list()
            for r in rows:
                if r.get("id") == pid:
                    r.update(extra, state=state, decided=time.time())
                    self._write(rows)
                    return r
        return None

    def pending(self) -> dict | None:

        return next((r for r in reversed(self.list()) if r.get("state") == "ждёт"), None)
