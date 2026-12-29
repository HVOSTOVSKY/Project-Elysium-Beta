"""Schedule recurring tasks."""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from ely.kernel import Context, Manifest, Plugin, Risk, tool

from .storage import ScheduleStore


@dataclass
class Task:
    id: str
    schedule: str
    kind: str
    payload: str
    chat_id: str = ""
    enabled: bool = True
    last_run: float = 0.0
    last_status: str = ""
    runs: int = 0
    overlap_policy: str = "skip"

    notify: str = "always"
    misfire_grace_sec: int = 60
    created: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return self.__dict__.copy()


@dataclass(eq=False)
class _QueuedRun:
    """A unique reservation and the most recent tick covered by this run."""

    through: float


@lru_cache(maxsize=256)
def _validated_fields(expr: str) -> tuple[str, ...]:
    fields = expr.split()
    if len(fields) != 5:
        raise ValueError("нужно пять полей: минуты часы дни месяцы дни-недели")
    for field_spec, (low, high) in zip(fields, ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7)), strict=True):
        for part in field_spec.split(","):
            if not re.fullmatch(r"(?:\*|\d+(?:-\d+)?)(?:/\d+)?", part):
                raise ValueError(f"неверное поле расписания «{field_spec}»")
            base, _, step = part.partition("/")
            if step and (int(step) < 1 or (base != "*" and "-" not in base)):
                raise ValueError("нужен положительный шаг после * или диапазона")
            if base != "*":
                left, _, right = base.partition("-")
                if not low <= int(left) <= int(right or left) <= high:
                    raise ValueError(f"«{part}» вне диапазона {low}–{high}")
    return tuple(fields)


def cron_match(expr: str, when: datetime) -> bool:
    """Test a timestamp against a five-field cron expression."""
    fields = _validated_fields(expr)
    values = (when.minute, when.hour, when.day, when.month, when.isoweekday() % 7)
    for index, (spec, value) in enumerate(zip(fields, values, strict=True)):
        if not _field_match(spec, value) and not (
                index == 4 and value == 0 and _field_match(spec, 7)):
            return False
    return True


DAYS = ["вс", "пн", "вт", "ср", "чт", "пт", "сб"]

def describe(expr: str) -> str:

    fields = str(expr or "").split()
    if len(fields) != 5:
        return expr
    minute, hour, dom, month, dow = fields
    if month != "*" or dom != "*":
        return expr
    if minute.startswith("*/") and hour == "*" and dow == "*":
        return f"каждые {minute[2:]} мин"
    if minute.isdigit() and hour == "*" and dow == "*":
        return f"каждый час в :{int(minute):02d}"
    if minute.isdigit() and hour.startswith("*/") and dow == "*":
        return f"каждые {hour[2:]} ч в :{int(minute):02d}"
    if not (minute.isdigit() and all(h.isdigit() for h in hour.split(","))):
        return expr
    at = ", ".join(f"{int(h):02d}:{int(minute):02d}" for h in hour.split(","))
    if dow == "*":
        return f"каждый день в {at}"
    if dow == "1-5":
        return f"по будням в {at}"
    if dow in ("0,6", "6,0", "6-7"):
        return f"по выходным в {at}"
    try:
        days = [DAYS[int(d) % 7] for d in dow.split(",")]
    except ValueError:
        return expr
    return f"{', '.join(days)} в {at}"

def next_run(expr: str, after: float, horizon_days: int = 8) -> float:
    """Find the next scheduled time after the given timestamp or return zero."""
    point = int(after // 60) * 60 + 60
    end = after + horizon_days * 86400
    try:
        while point <= end:
            if cron_match(expr, datetime.fromtimestamp(point)):
                return float(point)
            point += 60
    except ValueError:
        return 0.0
    return 0.0

def _field_match(spec: str, value: int) -> bool:
    for part in spec.split(","):
        step = 1
        if "/" in part:
            part, _, s = part.partition("/")
            step = int(s)
        if part in ("*", ""):
            if value % step == 0:
                return True
            continue
        if "-" in part:
            lo, _, hi = part.partition("-")
            if int(lo) <= value <= int(hi) and (value - int(lo)) % step == 0:
                return True
            continue
        if int(part) == value:
            return True
    return False

class SchedulerPlugin(Plugin):
    manifest = Manifest(name="scheduler", version="0.1.0",
                        provides=["service:scheduler", "tool:schedule_add"])

    def setup(self, ctx: Context) -> None:
        self.ctx = ctx
        self.log = ctx.log
        self.path: Path = ctx.cfg.paths.home / "schedule.json"
        self.tasks: dict[str, Task] = {}
        self.app = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        raw = getattr(ctx.cfg, "scheduler", None) or {}
        self.shell_allowlist = {str(x) for x in raw.get("shell_allowlist", [])}
        self.max_workers = max(1, int(raw.get("max_workers", 2)))
        self._executor = ThreadPoolExecutor(max_workers=self.max_workers,
                                            thread_name_prefix="scheduler")
        self._lease_lock = threading.RLock()
        self._store = ScheduleStore(self.path, Task, self.log)
        self._running: set[str] = set()
        self._queued: dict[str, _QueuedRun] = {}
        self._coalesced: dict[str, tuple[Task, float]] = {}
        self._load()

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, daemon=True, name="scheduler")
        self._thread.start()
        self.log.info("планировщик запущен, задач: %d", len(self.tasks))

    def stop(self) -> None:
        with self._lease_lock:
            self._stop.set()
            self._running.difference_update(self._queued)
            self._queued.clear()
            self._coalesced.clear()
        self._executor.shutdown(wait=False, cancel_futures=True)

    def teardown(self) -> None:
        self.stop()

    def health(self) -> tuple[bool, str]:
        if self._store.blocked:
            return False, "Restore schedule.json or schedule.json.bak"
        with self._lease_lock:
            if not self._store.current():
                return False, "Schedule changed on disk. Reload before running tasks."
        alive = bool(self._thread and self._thread.is_alive())
        return alive, f"{len(self.tasks)} задач"

    def _loop(self) -> None:

        while not self._stop.is_set():
            now = datetime.now()
            self._stop.wait(60 - now.second - now.microsecond / 1e6)
            if self._stop.is_set():
                return
            try:
                self.tick()
            except OSError:
                self.log.exception("Could not save task status")

    def tick(self) -> None:
        with self._lease_lock:
            if not self._store.current():
                return
            tasks = list(self.tasks.values())
        now = time.time()
        changed = False
        for task in tasks:
            if not task.enabled:
                continue
            try:
                due = self._due_times(task, now)
            except ValueError as error:
                task.last_status = f"плохое расписание: {error}"
                task.enabled = False
                changed = True
                continue
            if not due:
                continue
            scheduled = due[-1]
            if now - scheduled > task.misfire_grace_sec:
                task.last_run = scheduled
                task.last_status = (f"пропущено: опоздание {int(now - scheduled)} с "
                                    f"> {task.misfire_grace_sec} с")
                changed = True
                continue
            self._submit(task, scheduled)
        if changed:
            self._save()

    @staticmethod
    def _due_times(task: Task, now: float) -> list[float]:
        """Find missed cron runs since the last recorded execution, up to one day back."""
        start = task.last_run or task.created or now
        start = max(start, now - 86400)
        point = int(start // 60) * 60 + 60
        end = int(now // 60) * 60
        due: list[float] = []
        while point <= end:
            if cron_match(task.schedule, datetime.fromtimestamp(point)):
                due.append(float(point))
            point += 60
        return due

    def _cancel_waiting(self, task_id: str) -> None:
        self._coalesced.pop(task_id, None)
        if self._queued.pop(task_id, None) is not None:
            self._running.discard(task_id)

    def _submit(self, task: Task, scheduled: float, *, manual: bool = False) -> bool:
        with self._lease_lock:
            if (self._stop.is_set() or self.tasks.get(task.id) is not task
                    or not self._store.current()):
                return False
            if not manual and (not task.enabled or scheduled <= task.last_run):
                return False
            if task.id in self._running:
                if manual:
                    return False
                pending = self._coalesced.get(task.id)
                queued = self._queued.get(task.id)
                if ((pending and scheduled <= pending[1])
                        or (queued and scheduled <= queued.through)):
                    return False
                if task.overlap_policy == "coalesce":
                    self._coalesced[task.id] = (task, scheduled)
                elif queued:
                    queued.through = scheduled
                else:
                    self._update(task, last_run=scheduled)
                return False
            ticket = _QueuedRun(scheduled)
            self._queued[task.id] = ticket
            self._running.add(task.id)
            try:
                self._executor.submit(self._begin, task, ticket)
            except RuntimeError as error:
                self._cancel_waiting(task.id)
                self._update(task, last_status=f"не запущено: {error}")
                return False
            return True

    def _begin(self, task: Task, ticket: _QueuedRun) -> None:
        with self._lease_lock:
            # A replacement may reuse the same ID before this worker wakes up.
            if self._queued.get(task.id) is not ticket:
                return
            if (self._stop.is_set() or self.tasks.get(task.id) is not task
                    or not self._store.current()):
                self._cancel_waiting(task.id)
                return
            del self._queued[task.id]
            task.last_run = max(task.last_run, ticket.through)
        self._run(task)

    def run_once(self, task_id: str) -> tuple[bool, str]:
        """Run a foreground request before the command closes its profile."""
        with self._lease_lock:
            task = self.tasks.get(task_id)
            if not task:
                return False, f"нет задачи «{task_id}»"
            if self._stop.is_set():
                return False, "планировщик остановлен"
            if not self._store.current():
                return False, "расписание изменилось на диске, перечитайте его"
            if task_id in self._running:
                return False, f"задача «{task_id}» уже выполняется"
            self._running.add(task_id)
            task.last_run = time.time()
        return self._run(task)

    def _run(self, task: Task) -> tuple[bool, str]:
        task.runs += 1
        task.last_status = "выполняется"
        self.log.info("задача %s пошла", task.id)
        try:
            if task.kind == "shell":
                result = self._run_shell(task)
            else:
                result = self._run_ask(task)
            if str(result).lstrip().casefold().startswith(
                ("ошибка", "отменено", "приложение не подключено")
            ):
                task.last_status = str(result).strip()[:120]
            elif task.last_status == "выполняется":
                task.last_status = "ок"
        except Exception as error:
            result = f"ошибка: {error}"
            task.last_status = result[:120]
            self.log.exception("задача %s упала", task.id)
        finally:
            with self._lease_lock:
                status = task.last_status
                self._running.discard(task.id)
                pending = self._coalesced.pop(task.id, None)
                self._save()
                if pending:
                    self._submit(*pending)
        failed = status != "ок"
        outcome = result or status

        (self.log.warning if failed else self.log.info)(
            "задача %s: %s", task.id, str(result)[:600])
        talk = task.notify == "always" or (task.notify == "on_error" and failed)
        if task.chat_id and result and talk:
            try:
                self._notify(task, result)
            except (OSError, RuntimeError) as error:
                self.log.warning("Task %s notification failed: %s", task.id, type(error).__name__)
        return not failed, outcome

    def _run_shell(self, task: Task) -> str:
        """Use the central executor so shell commands pass through the safety checks."""
        if self.app is None:
            return "приложение не подключено"
        command = task.payload.strip()

        parts = command.split()
        allowed = any(parts[:len(w.split())] == w.split()
                      for w in self.shell_allowlist if w.split())
        if not self.shell_allowlist or not allowed:
            return ("ОТМЕНЕНО: фоновый shell разрешает только команды из "
                    "scheduler.shell_allowlist")
        return self.app.execute_tool("shell", {"command": command, "timeout": 600},
                                     background=True, allowed_commands=self.shell_allowlist)[:3000]

    def _run_ask(self, task: Task) -> str:
        if self.app is None:
            return "приложение не подключено"
        ok, _ = self.app.llm.health()
        if not ok:

            task.last_status = "отложено: модель недоступна"
            self.log.info("задача %s отложена: модель не поднята", task.id)
            return ""
        agent = self.app.agent(session_id=f"cron-{task.id}", scope="cron",
                               approve=lambda a, r: False)
        try:
            turn = agent.ask(task.payload)
            if turn.stopped:
                task.last_status = f"прервано: {turn.stopped}"[:120]
            return turn.text
        finally:
            agent.close()

    def _notify(self, task: Task, text: str) -> None:
        body = f"**{task.id}**\n{text}"
        from ely.kernel.notify import deliver

        chat = str(task.chat_id)
        if not chat.isascii() or not chat.isdigit():
            return
        deliver(self.app, body, chat_id=int(chat), kind="warn"
                if "ошиб" in text.lower() or "fail" in text.lower() else "info")

    def _load(self) -> None:
        with self._lease_lock:
            self.tasks = self._store.load()

    def _save(self) -> None:
        with self._lease_lock:
            self._store.save([task.to_dict() for task in self.tasks.values()])

    def _update(self, task: Task, **changes) -> None:
        previous = {key: getattr(task, key) for key in changes}
        vars(task).update(changes)
        try:
            self._save()
        except OSError:
            vars(task).update(previous)
            raise

    @tool("Schedule a recurring task. Use five cron fields such as 0 9 * * 1-5 and kind ask or "
          "shell. Confirm timing and destination.",
          risk=Risk.WRITE)
    def schedule_add(self, task_id: str, schedule: str, payload: str,
                     kind: str = "ask", chat_id: str = "",
                     overlap_policy: str = "skip", misfire_grace_sec: int = 60) -> str:
        try:
            cron_match(schedule, datetime.now())
        except ValueError as e:
            return f"ОШИБКА: {e}"
        if not task_id.strip() or not payload.strip():
            return "ОШИБКА: нужны имя и текст задачи"
        if chat_id == "current":
            from ely.core.scope import current_scope
            scope = current_scope()
            if not re.fullmatch(r"(?:tg|telegram):[1-9][0-9]*", scope):
                return "ОШИБКА: текущий чат не личный Telegram, задача не создана"
            chat_id = scope.split(":", 1)[1]
        if kind not in ("shell", "ask"):
            return "kind бывает только 'shell' или 'ask'"
        if overlap_policy not in ("skip", "coalesce"):
            return "overlap_policy бывает только 'skip' или 'coalesce'"
        with self._lease_lock:
            if task_id in self.tasks:
                return f"ОШИБКА: задача «{task_id}» уже существует"
            self.tasks[task_id] = Task(
                id=task_id, schedule=schedule, kind=kind, payload=payload,
                chat_id=chat_id, overlap_policy=overlap_policy,
                misfire_grace_sec=max(0, int(misfire_grace_sec)))
            try:
                self._save()
            except OSError:
                self.tasks.pop(task_id, None)
                raise
        return f"задача «{task_id}» поставлена: {schedule}"

    @tool("Run a scheduled task now by its ID.")
    def run_task(self, task_id: str) -> str:

        task = self.tasks.get(task_id)
        if task is None:
            return f"нет задачи {task_id}"
        if not self._submit(task, time.time(), manual=True):
            return f"не удалось поставить задачу {task_id} в очередь"
        return f"задача {task_id} поставлена в очередь"

    @tool("List scheduled tasks and their status.")
    def schedule_list(self) -> str:
        if not self.tasks:
            return "задач нет"
        rows = []
        for t in self.tasks.copy().values():
            last = (datetime.fromtimestamp(t.last_run).strftime("%d.%m %H:%M")
                    if t.last_run else "ни разу")
            mark = "" if t.enabled else " (выключена)"
            rows.append(f"{t.id}{mark}: {t.schedule} [{t.kind}] "
                        f"последний запуск {last}, всего {t.runs}, {t.last_status}")
        return "\n".join(rows)

    NOTIFY = ("always", "on_error", "never")

    def set_enabled(self, task_id: str, on: bool) -> str:
        """Disable a task and keep its history."""
        with self._lease_lock:
            task = self.tasks.get(task_id)
            if task is None:
                return f"нет задачи «{task_id}»"
            changes: dict[str, bool | float | str] = {"enabled": bool(on)}
            if on:
                changes["last_run"] = time.time()
                if task.last_status.startswith("плохое расписание"):
                    changes["last_status"] = ""
            self._update(task, **changes)
            if not on:
                self._cancel_waiting(task_id)
            return f"«{task_id}» {'включена' if on else 'выключена'}"

    def set_notify(self, task_id: str, mode: str) -> str:
        with self._lease_lock:
            task = self.tasks.get(task_id)
            if task is None:
                return f"нет задачи «{task_id}»"
            if mode not in self.NOTIFY:
                return f"режим бывает: {', '.join(self.NOTIFY)}"
            self._update(task, notify=mode)
            return f"«{task_id}»: уведомления — {mode}"

    @staticmethod
    def task_version(task):
        raw = json.dumps(task.to_dict(), sort_keys=True).encode()
        return hashlib.sha256(raw).hexdigest()

    @staticmethod
    def upcoming(task):
        return next_run(task.schedule, time.time()) if task.enabled else 0

    def create_reminder(self, task_id, schedule, payload, chat_id):
        with self._lease_lock:
            if task_id in self.tasks:
                return False
            self.schedule_add(task_id, schedule, payload, chat_id=chat_id)
            return task_id in self.tasks

    def control(self, task_id, version, action):
        with self._lease_lock:
            task = self.tasks.get(task_id)
            if task is None or self.task_version(task) != version:
                return False
            if action == "notify":
                current = self.NOTIFY.index(task.notify) if task.notify in self.NOTIFY else -1
                self.set_notify(task_id, self.NOTIFY[(current + 1) % len(self.NOTIFY)])
            elif action in ("enable", "pause"):
                self.set_enabled(task_id, action == "enable")
            elif action == "remove" and not self.is_running(task_id):
                self.schedule_remove(task_id)
            elif action == "run" and not self.is_running(task_id):
                return self._submit(task, time.time(), manual=True)
            else:
                return False
            return True

    def is_running(self, task_id: str) -> bool:
        with self._lease_lock:
            return task_id in self._running

    @tool("Remove a scheduled task by ID when requested.", risk=Risk.WRITE)
    def schedule_remove(self, task_id: str) -> str:
        with self._lease_lock:
            if task_id not in self.tasks:
                return f"нет задачи «{task_id}»"
            remaining = self.tasks.copy()
            del remaining[task_id]
            self._store.save([task.to_dict() for task in remaining.values()])
            self.tasks = remaining
            self._cancel_waiting(task_id)
        return f"задача «{task_id}» удалена"

    @tool("Read the current local date and time.")
    def now(self) -> str:
        n = datetime.now().astimezone()
        days = ["понедельник", "вторник", "среда", "четверг",
                "пятница", "суббота", "воскресенье"]
        return (f"{n.strftime('%d.%m.%Y %H:%M:%S')}, {days[n.weekday()]}, "
                f"пояс {n.tzname()} (UTC{n.strftime('%z')})")
