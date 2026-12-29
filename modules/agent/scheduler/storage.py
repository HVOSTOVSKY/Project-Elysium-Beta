"""Persist one complete schedule generation and its previous readable copy."""

import hashlib
import json
import math
from pathlib import Path

from ely.core.studio_store import atomic_write, write_guard


def _read(path):
    if path.is_symlink():
        raise OSError("Schedule files must be regular files")
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _parse(contents, task_type):
    entries = json.loads(contents)
    if not isinstance(entries, list):
        raise ValueError("Expected a list of scheduled tasks")
    result = {}
    for entry in entries:
        task = task_type(**entry)
        if (
            not all(
                isinstance(value, str) and value.strip()
                for value in (task.id, task.payload, task.schedule)
            )
            or task.id in result
            or task.kind not in ("ask", "shell")
            or task.overlap_policy not in ("skip", "coalesce")
            or task.notify not in ("always", "on_error", "never")
            or not isinstance(task.last_status, str)
            or type(task.chat_id) not in (str, int)
            or type(task.enabled) is not bool
            or any(
                type(n) is not int or n < 0 for n in (task.runs, task.misfire_grace_sec)
            )
            or any(
                type(n) not in (float, int)
                or not 0 <= n <= 253402300799
                or not math.isfinite(n)
                for n in (task.created, task.last_run)
            )
        ):
            raise ValueError("Invalid or duplicate task")
        result[task.id] = task
    return result


class ScheduleStore:
    def __init__(self, path: Path, task_type, log):
        self.path = path
        self.backup = path.with_suffix(".json.bak")
        self.task_type = task_type
        self.log = log
        self.primary = None
        self.fallback = None
        self.blocked = True

    def load(self):
        self.blocked = True
        self.primary = self.fallback = None
        for path in (self.path, self.backup):
            try:
                contents = _read(path)
            except OSError as error:
                self.log.error("Cannot read %s (%s)", path.name, type(error).__name__)
                return {}
            if contents is None:
                continue
            if path == self.path:
                self.primary = contents
            else:
                self.fallback = contents
            try:
                tasks = _parse(contents, self.task_type)
            except (ValueError, TypeError, RecursionError):
                self.log.error("Invalid schedule in %s", path.name)
                continue
            if path == self.backup:
                self.log.warning("Loaded tasks from %s", path.name)
            self.blocked = False
            return tasks
        self.blocked = self.primary is not None or self.fallback is not None
        return {}

    def current(self):
        try:
            return (
                not self.blocked
                and _read(self.path) == self.primary
                and (self.fallback is None or _read(self.backup) == self.fallback)
            )
        except OSError:
            return False

    def save(self, entries):
        if self.blocked:
            raise OSError("Restore a readable schedule before editing tasks")
        try:
            data = json.dumps(entries, ensure_ascii=False, indent=1).encode()
            _parse(data, self.task_type)
            with write_guard(self.path.parent):
                if not self.current():
                    raise OSError("Schedule changed on disk. Reload before editing")
                if self.primary is not None:
                    if self.fallback is None:
                        atomic_write(self.backup, self.primary)
                    else:
                        digest = hashlib.sha256(self.primary).hexdigest()
                        damaged = self.path.with_name(
                            f"{self.path.name}.{digest}.rejected"
                        )
                        if _read(damaged) not in (None, self.primary):
                            raise OSError("Conflicting schedule recovery copy")
                        atomic_write(damaged, self.primary)
                atomic_write(self.path, data)
                self.primary = data
                self.fallback = None
        except (TypeError, ValueError) as error:
            raise OSError("Cannot save the schedule") from error
