"""Reconcile explicitly staged history edits with their committed SQLite boundary."""

from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
import stat
import tempfile
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path


class JournalConflict(ValueError):
    """The transcript cannot safely be read or changed."""


@dataclass(frozen=True)
class Trim:
    original: os.stat_result
    staged: Path
    cutoff: float
    src: str
    dst: str

    def remember(self, db, session: str) -> None:
        if not db.in_transaction:
            raise JournalConflict("Нет транзакции для изменения журнала.")
        db.execute("CREATE TABLE IF NOT EXISTS journal_edits(session TEXT PRIMARY KEY, "
                   "cutoff REAL NOT NULL, src TEXT NOT NULL, dst TEXT NOT NULL)")
        db.execute("INSERT INTO journal_edits(session,cutoff,src,dst) VALUES(?,?,?,?)",
                   (session, self.cutoff, self.src, self.dst))


def prepare(path: Path, cutoff: float, stack: ExitStack) -> Trim | None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise JournalConflict("Не удалось проверить журнал партии.")
    src, dst = hashlib.sha256(), hashlib.sha256()
    folder = stack.enter_context(tempfile.TemporaryDirectory(dir=path.parent))
    staged = Path(folder) / "history"
    with path.open("rb") as source, staged.open("wb") as target:
        if not os.path.samestat(info, os.fstat(source.fileno())):
            raise JournalConflict("Изменился журнал партии.")
        for line in source:
            try:
                row = json.loads(line)
                if not isinstance(row, dict):
                    raise ValueError
                stamp = row.get("t", 0)
                if type(stamp) not in (float, int) or not math.isfinite(stamp):
                    raise ValueError
            except (ValueError, RecursionError, OverflowError):
                raise JournalConflict("Повреждён журнал партии.") from None
            src.update(line)
            if stamp < cutoff:
                target.write(line)
                dst.update(line)
        target.flush()
        os.fsync(target.fileno())
    return Trim(info, staged, cutoff, src.hexdigest(), dst.hexdigest())


def pending(db, session: str):
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='journal_edits'").fetchone():
        return db.execute("SELECT cutoff,src,dst FROM journal_edits WHERE session=?", (session,)).fetchone()
    return None


def _publish(path, edit, src, dst):
    if edit is None:
        raise JournalConflict("Не найден журнал партии.")
    current, old = path.lstat(), edit.original
    if (not os.path.samestat(old, current) or old.st_size != current.st_size
            or old.st_mtime_ns != current.st_mtime_ns or old.st_ctime_ns != current.st_ctime_ns):
        raise JournalConflict("Изменился журнал партии. Файл оставлен без правок.")
    if edit.src != dst:
        if edit.src != src or edit.dst != dst:
            raise JournalConflict("Изменился журнал партии. Файл оставлен без правок.")
        edit.staged.replace(path)
    if os.name == "posix":
        fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def reconcile(db, journal, prepared: Trim | None = None) -> bool:
    """Claim the exact edit in a write transaction. A failed commit is safe to replay."""
    session = journal.session_id
    try:
        row = pending(db, session)
        if row is None:
            return False
        cutoff, src, dst = row
        if (type(cutoff) not in (int, float) or not math.isfinite(cutoff) or cutoff <= 0
                or not all(isinstance(v, str) and len(v) == 64 for v in (src, dst))):
            raise JournalConflict("Повреждена граница журнала партии.")
        if db.in_transaction:
            raise JournalConflict("Сначала завершите транзакцию журнала партии.")
        with ExitStack() as stack:
            edit = prepared or prepare(journal.path, cutoff, stack)
            with db.transaction() if hasattr(db, "transaction") else db:
                if not db.in_transaction:
                    db.execute("BEGIN IMMEDIATE")
                claim = db.execute("DELETE FROM journal_edits WHERE session=? AND cutoff=? AND src=? AND dst=?",
                                   (session, cutoff, src, dst))
                if claim.rowcount:
                    _publish(journal.path, edit, src, dst)
                elif pending(db, session) is not None:
                    raise JournalConflict("Изменилась граница журнала партии.")
        return True
    except (OSError, sqlite3.Error) as error:
        raise JournalConflict("Не удалось обновить журнал партии. Повторите попытку.") from error
