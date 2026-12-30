"""Serialize SQLite operations and track snapshot versions, rollbacks and wait times."""

from __future__ import annotations

import contextlib
import logging
import sqlite3
import threading
import time

_log = logging.getLogger("ely.store")

class _Result:

    __slots__ = ("rows", "rowcount", "lastrowid")

    def __init__(self, rows: list, rowcount: int, lastrowid):
        self.rows = rows
        self.rowcount = rowcount
        self.lastrowid = lastrowid

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self) -> list:
        return self.rows

    def __iter__(self):
        return iter(self.rows)

class SQLiteConnection:

    RETRY_DELAYS = (0.2, 0.5)

    def __init__(self, conn: sqlite3.Connection, *, slow_lock: float):
        self._slow_lock = slow_lock
        self._conn = conn
        self._lock = threading.RLock()

        self._hold = 0
        self._holder = ""
        self._rollbacks = 0
        self._held_since = 0.0
        self._commit_seconds = 0.0

    @staticmethod
    def _busy(error: sqlite3.Error) -> bool:
        code = getattr(error, "sqlite_errorcode", None)
        if code is None:
            return str(error).lower() in ("database is locked", "database is busy")
        # A stale WAL snapshot needs a new transaction, not another statement.
        return code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_BUSY_RECOVERY)

    def _with_retry(self, fn):
        """Share the configured wait budget between SQLite and early retries."""
        started = time.monotonic()
        attempt = 0
        original = None
        try:
            while True:
                try:
                    return fn()
                except sqlite3.OperationalError as error:
                    if not self._busy(error) or attempt >= len(self.RETRY_DELAYS):
                        raise
                    if original is None:
                        original = self._conn.execute("PRAGMA busy_timeout").fetchone()[0]
                    delay = self.RETRY_DELAYS[attempt]
                    deadline = started + original / 1000
                    if time.monotonic() + delay >= deadline:
                        raise
                    time.sleep(delay)
                    remaining = int((deadline - time.monotonic()) * 1000)
                    if remaining <= 0:
                        raise
                    self._conn.execute(f"PRAGMA busy_timeout={remaining}")
                    attempt += 1
        finally:
            if attempt:
                self._conn.execute(f"PRAGMA busy_timeout={original}")

    def _take(self) -> None:
        """Acquire the lock and log the holder when a wait runs long."""
        start, holder = time.monotonic(), self._holder
        self._lock.acquire()
        waited = time.monotonic() - start
        if waited >= self._slow_lock:
            _log.warning("ждал замок базы %.1f с — держал: %s", waited, holder or "короткие запросы")

    @contextlib.contextmanager
    def _locked(self):
        self._take()
        try:
            yield
        finally:
            self._lock.release()

    def _begin(self, label: str) -> None:
        if self._hold == 0:

            if self._conn.in_transaction:
                self._commit_or_rollback()
            self._holder = label or "транзакция"
            self._commit_seconds = 0.0
            self._held_since = time.monotonic()
        self._hold += 1

    def _end_note(self) -> None:
        """Measure the time spent holding the lock on the outermost exit."""
        if self._hold == 0 and self._held_since:
            held = time.monotonic() - self._held_since
            if held >= self._slow_lock:
                _log.warning(
                    "замок базы держали %.1f с (commit %.3f с) %s",
                    held, self._commit_seconds, self._holder,
                )
            self._holder, self._held_since = "", 0.0

    @property
    def in_transaction(self) -> bool:
        with self._lock:
            return self._conn.in_transaction

    def version(self) -> tuple[int, int, int]:
        """Track local writes, rollbacks and commits from other connections."""
        with self._lock:
            external = self._conn.execute("PRAGMA data_version").fetchone()[0]
            return self._conn.total_changes, self._rollbacks, external

    def _rollback(self) -> None:
        self._rollbacks += 1
        self._conn.rollback()

    def execute(self, sql: str, params: tuple = ()) -> _Result:
        with self._locked():
            self._rollbacks += sql.lstrip()[:8].upper() == "ROLLBACK"
            cur = self._with_retry(lambda: self._conn.execute(sql, params))
            rows = cur.fetchall() if cur.description else []
            return _Result(rows, cur.rowcount, cur.lastrowid)

    def executescript(self, sql: str) -> None:
        with self._locked():
            # SQLite may have committed a prefix before the failing statement.
            self._conn.executescript(sql)

    def commit(self) -> None:
        with self._locked():
            if self._hold:
                return
            self._commit_or_rollback()

    def _commit_or_rollback(self) -> None:
        started = time.monotonic()
        try:
            try:
                self._with_retry(self._conn.commit)
            finally:
                if self._held_since:
                    self._commit_seconds += time.monotonic() - started
        except sqlite3.Error:
            try:
                self._rollback()
            except sqlite3.Error as error:
                _log.warning("откат после сбоя commit не прошёл: %s", error)
            raise

    def open_hold(self, label: str = ""):

        self._take()
        try:
            self._begin(label)
        except BaseException:
            self._lock.release()
            raise
        closed = False

        def closer(ok: bool = True) -> None:
            nonlocal closed
            if closed:
                return
            closed = True
            try:
                self._hold = max(0, self._hold - 1)
                if self._hold == 0:
                    if ok:
                        self._commit_or_rollback()
                    else:
                        try:
                            self._rollback()
                        except sqlite3.Error as error:
                            _log.warning("откат хода не прошёл: %s", error)
            finally:
                try:
                    self._end_note()
                finally:
                    self._lock.release()

        return closer

    @contextlib.contextmanager
    def busy_limit(self, milliseconds: int):
        """Cap each SQLite lock wait while holding the connection exclusively."""
        if type(milliseconds) is not int or milliseconds < 0:
            raise ValueError("Invalid SQLite wait limit")
        with self._locked():
            previous = self._conn.execute("PRAGMA busy_timeout").fetchone()[0]
            if previous <= milliseconds:
                yield
                return
            self._conn.execute(f"PRAGMA busy_timeout={milliseconds}")
            try:
                yield
            finally:
                self._conn.execute(f"PRAGMA busy_timeout={previous}")

    @contextlib.contextmanager
    def transaction(self, label: str = ""):
        """Keep failed nested writes out of a caller that catches the error and commits."""
        finish = self.open_hold(label)
        try:
            with self.savepoint() if self._hold > 1 else contextlib.nullcontext():
                yield self
        except BaseException:
            finish(False)
            raise
        else:
            finish()

    @contextlib.contextmanager
    def savepoint(self):
        """Run a nested transaction without rolling back other changes in the current turn."""
        with self._locked():
            name = f"sp_{id(threading.current_thread())}_{time.monotonic_ns()}"

            if self._hold and not self._conn.in_transaction:
                self._conn.execute("BEGIN")
            self._conn.execute(f"SAVEPOINT {name}")
            self._hold += 1
            try:
                yield self
            except BaseException:
                self._rollbacks += 1
                # SQLite can roll back the entire transaction, removing all savepoints.
                if self._conn.in_transaction:
                    self._conn.execute(f"ROLLBACK TO {name}")
                    self._conn.execute(f"RELEASE {name}")
                raise
            else:
                self._conn.execute(f"RELEASE {name}")
            finally:
                self._hold -= 1
                if self._hold == 0:
                    self._commit_or_rollback()

    def close(self) -> None:
        with self._lock:
            self._conn.close()
