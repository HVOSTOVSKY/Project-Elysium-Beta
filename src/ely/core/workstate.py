"""Track structured task state alongside the conversation history."""
from __future__ import annotations

import json
import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ely.i18n import pack


def failure_category(result: str) -> str:
    text = result.lower()
    started = result.lstrip().lower()
    failed = started.startswith(("отменено", "отклонено", "запрещено", "ошибка",
                                "traceback", "не удалось", "таймаут", "остановлено"))
    failed = failed or bool(re.search(r"\[код возврата [1-9]\d*\]", text))
    if not failed:
        return ""
    if any(marker in text for marker in ("своп занят", "машина уже задыхается", "мало памяти")):
        return "resource"
    if any(marker in text for marker in ("не суперпользователь", "требуется указать пароль", "запрещено")):
        return "permission"
    if "таймаут" in text or "timed out" in text:
        return "timeout"
    if "ничего не нашлось" in text or "поиск ничего не дал" in text:
        return "empty"
    if any(marker in text for marker in ("no such file", "not found", "нет такого")):
        return "not_found"
    if ("код возврата" in text and "[код возврата 0]" not in text) \
            or started.startswith(("traceback", "ошибка", "не удалось")):
        return "command"
    if started.startswith(("отменено", "отклонено")):
        return "cancelled"
    return ""


def _files(args: dict[str, Any]) -> tuple[str, ...]:
    found = {str(args[key]) for key in ("path", "file", "filename", "target")
             if args.get(key)}
    for key in ("paths", "files"):
        value = args.get(key)
        if isinstance(value, list):
            found.update(str(item) for item in value)
    return tuple(sorted(found))[:8]


@dataclass
class FailureRecord:
    category: str
    tool: str
    approach: str
    command: str = ""
    files: tuple[str, ...] = ()
    attempts: int = 0
    last_green: str = ""
    falsified: list[str] = field(default_factory=list)

    @property
    def requires_change(self) -> bool:
        return self.attempts >= 2


@dataclass(frozen=True)
class Completion:
    status: str
    reason: str


@dataclass(frozen=True)
class CheckRecord:
    command: str
    ok: bool


EDIT_TOOLS = frozenset({"patch", "write_file", "edit_file", "selfdev_write", "selfdev_edit"})


def is_check(command: str) -> bool:

    if any(c in command for c in '|;&<>$\x60\n'):
        return False
    try:
        args = shlex.split(command)
    except ValueError:
        return False
    if not args or any(x in args for x in ('--help', '-h', '--version', '--collect-only')):
        return False
    if re.fullmatch(r'python(?:3(?:\.\d+)?)?', Path(args[0]).name):
        if len(args) > 2 and args[1] == '-m':
            args = args[2:]
        else:
            return len(args) > 1 and Path(args[1]).match('tests/test_*.py')
    app = Path(args[0]).name
    return (app in {'pytest', 'mypy', 'unittest'} or
            (len(args) > 1 and (app, args[1]) in {
                ('ruff', 'check'), ('cargo', 'test'), ('cargo', 'check'),
                ('cargo', 'clippy'), ('npm', 'test'), ('go', 'test')}))


@dataclass
class WorkState:
    goal: str = ""
    constraints: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    commands: list[str] = field(default_factory=list)
    last_green: str = ""
    current_error: str = ""
    next_action: str = ""
    failures: dict[tuple[str, str, str], FailureRecord] = field(default_factory=dict)
    edits: list[str] = field(default_factory=list)
    checks: list[CheckRecord] = field(default_factory=list)

    project_revision: str = ""
    review_revision: str | None = None
    locale: str = "ru"

    def _project_receipt(self, name: str, result: str) -> None:
        try:
            data, _ = json.JSONDecoder().raw_decode(result.lstrip())
        except (ValueError, RecursionError):
            data = None
        review = name == "goal_project_review"
        revision = ""
        if isinstance(data, dict) and data.get("ok") is True:
            items = data.get("reports" if review else "results")
            key = "complete" if review else "ok"
            if (isinstance(items, list) and items
                    and all(isinstance(item, dict) and item.get(key, True) is True for item in items)
                    and isinstance(data.get("revision"), str)):
                revision = data["revision"].strip()
        if review:
            self.review_revision = revision
        else:
            self.project_revision = revision
            self.checks = [c for c in self.checks if c.command != name]
            self.checks.append(CheckRecord(name, bool(revision)))

    def observe_tool(self, name: str, args: dict, result: str) -> FailureRecord | None:
        files = _files(args)
        for path in files:
            if path not in self.files:
                self.files.append(path)
        self.files = self.files[-12:]
        command = str(args.get("command") or args.get("code") or "")
        if result.startswith("ЗАПРЕЩЕНО: инструмент вне прав"):
            return None
        if command:
            self.commands.append(command[:500])
            self.commands = self.commands[-12:]
        category = failure_category(result)
        if name in EDIT_TOOLS and not category:
            self.checks = [c for c in self.checks if not c.ok]
            self.failures = {k: v for k, v in self.failures.items() if not is_check(v.command)}
            self.edits.extend(path for path in files if path not in self.edits)
            self.project_revision = ""
        if name in ("goal_project_check", "goal_project_review"):
            self._project_receipt(name, result)
        if name == "shell" and not args.get("background") and is_check(command):
            check_id = (str(args["cwd"]) + ": " if args.get("cwd") else "") + command
            self.checks = [c for c in self.checks if c.command != check_id]
            self.checks.append(CheckRecord(check_id, not category and result.startswith("[ок]")))

        if not category:
            self.last_green = f"{name}: {result.partition(chr(10))[0][:160]}"
            self.current_error = ""
            return None
        approach = json.dumps(args, ensure_ascii=False, sort_keys=True)[:2000]
        key = (name, category, approach)
        record = self.failures.get(key)
        if record is None:
            record = FailureRecord(category, name, approach, command[:500], files)
            self.failures[key] = record
        record.attempts += 1
        record.last_green = self.last_green
        summary = " ".join(result.split())[:240]
        if summary not in record.falsified:
            record.falsified.append(summary)
        record.falsified = record.falsified[-4:]
        self.current_error = f"{name}/{category}: {summary}"
        return record

    def has_work_evidence(self) -> bool:
        return bool(self.edits or self.checks or self.review_revision is not None)

    def observe_verification(self, paths: list[str]) -> None:
        for path in paths:
            command = f"автопроверка: {path}"
            if path in self.edits and all(check.command != command for check in self.checks):
                self.checks.append(CheckRecord(command, True))

    def review_only_success(self) -> bool:
        return (
            not self.edits and not self.commands and not self.failures
            and bool(self.project_revision)
            and self.project_revision == self.review_revision
            and len(self.checks) == 1
            and self.checks[0].command == "goal_project_check"
            and self.completion().status == "done"
        )

    def factual_report(self) -> str:
        completion = self.completion()
        labels = pack(self.locale)["work"]
        lines = [labels["facts"], f"{labels['status']} {completion.status} — {completion.reason}"]
        changed = list(dict.fromkeys(self.edits))
        if changed:
            lines.append(f"{labels['changed']} {len(changed)} — " + ", ".join(changed[-6:]))
        if self.checks:
            passed = sum(check.ok for check in self.checks)
            lines.append(f"{labels['checks']} {passed}/{len(self.checks)} · "
                         f"{labels['last']} {self.checks[-1].command}")
        return "\n".join(lines)

    def completion(self) -> Completion:
        labels = pack(self.locale)["work"]
        if any(record.requires_change for record in self.failures.values()) \
                and (self.edits or self.checks or self.commands):
            return Completion("blocked", labels["repeat"])
        fatal = any(record.category != "cancelled" for record in self.failures.values())
        if self.current_error and fatal and (self.edits or self.checks or self.commands):
            return Completion("blocked", f"{labels['operation']}: {self.current_error}")
        if any(not check.ok for check in self.checks):
            return Completion("blocked", labels["failed"])
        if self.review_revision is not None and (
                not self.review_revision or self.review_revision != self.project_revision):
            return Completion("blocked", labels["approval"])
        if self.edits and not any(not c.command.startswith("автопроверка: ") for c in self.checks):
            verified = {c.command.removeprefix("автопроверка: ") for c in self.checks}
            if not verified.issuperset(self.edits):
                return Completion("partial", labels["partial"])
        return Completion("done", labels["done"])

    def must_change(self, name: str, args: dict) -> bool:
        approach = json.dumps(args, ensure_ascii=False, sort_keys=True)[:2000]
        return any(record.tool == name and record.approach == approach
                   and record.requires_change for record in self.failures.values())

    def prompt(self) -> str:
        if not (self.files or self.commands or self.current_error or self.constraints
                or self.has_work_evidence() or self.next_action):
            return ""
        labels = pack(self.locale)["work"]
        avoid = [[r.tool, r.category, r.attempts] for r in self.failures.values()
                 if r.requires_change][-3:]
        state = {
            "goal": self.goal[:500], "constraints": self.constraints[-6:],
            "files": self.files[-6:], "last_command": self.commands[-1:],
            "success": self.last_green, "error": self.current_error,
            "status": self.completion().status, "avoid": avoid,
            "next": labels["change"] if avoid else self.next_action[:500],
        }
        if self.review_revision is not None:
            state["review"] = self.review_revision
            state["checked"] = self.project_revision
        return labels["snapshot"] + "\n" + json.dumps(state, ensure_ascii=False)

    def before_compaction(self, messages: list[dict]) -> list[dict]:
        text = self.prompt()
        if not text:
            return messages
        return [*messages, {"role": "user", "content": text}]
