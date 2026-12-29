"""Dispatch events to registered handlers."""

from __future__ import annotations

import contextvars
import copy
import dataclasses
import logging
import threading
import time
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

HOOK_SLOW = 2.0
HOOK_TIMEOUT = 0.1
HOOKS_BUDGET = 30.0


LATE_HOOKS_LIMIT = 3


NOTIFY_WORKERS = 4
NOTIFY_PENDING = 64


FAILS_ALARM = (2, 10, 50)

log = logging.getLogger("ely.bus")


CANCELLABLE = {"tool.pre", "tool.executing", "turn.start", "model.swap.pre", "session.start"}


@dataclass(frozen=True)
class HookOutcome:
    owner: str
    state: str
    seconds: float = 0.0
    error: str = ""


@dataclass(eq=False, slots=True)
class HookReceipt:
    """One isolated invocation, without retaining the event or its payload."""
    merged: bool = False


@dataclass
class Event:
    name: str
    data: dict[str, Any] = field(default_factory=dict)
    cancelled: bool = False
    reason: str = ""
    outcomes: list[HookOutcome] = field(default_factory=list)

    receipt: HookReceipt | None = field(default=None, repr=False, compare=False)

    def cancel(self, reason: str) -> None:
        if self.name not in CANCELLABLE:
            log.warning("попытка отменить неотменяемое событие %s", self.name)
            return
        self.cancelled = True
        self.reason = reason

    def __getitem__(self, key: str) -> Any:
        return self.data[key]

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)


class Bus:
    def __init__(self) -> None:
        self._subs: dict[str, list[tuple[int, str, Callable, bool]]] = defaultdict(list)
        self._fails: dict[tuple[str, str], int] = {}
        self._subs_lock = threading.Lock()


        self.counters: dict[str, float] = defaultdict(float)
        self._counters_lock = threading.Lock()
        self._fails_lock = threading.Lock()
        self._closed = False
        self._notify_lock = threading.Lock()
        self._notify_slots = threading.BoundedSemaphore(NOTIFY_PENDING + NOTIFY_WORKERS)
        self._notify_executor: ThreadPoolExecutor | None = None

    def _inc(self, key: str, amount: float = 1.0) -> None:
        with self._counters_lock:
            self.counters[key] += amount

    def stats(self) -> dict[str, float]:

        with self._counters_lock:
            return dict(self.counters)

    def on(self, event: str, fn: Callable[[Event], None], *,
           owner: str = "?", priority: int = 50, blocking: bool = False) -> None:



        with self._subs_lock:
            self._subs[event] = sorted([*self._subs[event], (priority, owner, fn, blocking)],
                                       key=lambda t: t[0])

    def off(self, owner: str) -> None:
        with self._subs_lock:
            for event in list(self._subs):
                self._subs[event] = [s for s in self._subs[event] if s[1] != owner]

    def emit(self, event_name: str, *, hook_timeout: float | None = None,
             hook_owners: frozenset[str] | None = None, **data: Any) -> Event:

        ev = Event(event_name, data)
        limit = HOOK_TIMEOUT if hook_timeout is None else float(hook_timeout)
        spent = 0.0
        late = 0
        skip_optional = False
        self._inc(f"event.{event_name}")
        for _prio, owner, fn, blocking in list(self._subs.get(event_name, ())):
            if hook_owners is not None and owner not in hook_owners:
                continue
            if not skip_optional and spent > HOOKS_BUDGET:
                log.warning("хуки события %s съели %.1f с — остальные пропущены "
                            "кроме обязательных", event_name, spent)
                skip_optional = True
            if not skip_optional and late >= LATE_HOOKS_LIMIT:
                log.error("на событии %s опоздали %d хуков подряд — остались "
                          "только обязательные", event_name, late)
                skip_optional = True
            if skip_optional and not blocking:
                continue
            outcome = self._run_hook(ev, owner, fn, event_name, limit, blocking)
            if outcome.state == "late":
                spent += outcome.seconds
                late += 1
                continue
            late = 0
            if not blocking:
                spent += outcome.seconds
            if ev.cancelled:
                log.info("событие %s отменено хуком %s: %s",
                         event_name, owner, ev.reason)
                break
        return ev

    def _run_hook(self, ev: Event, owner: str, fn: Callable, event_name: str,
                  limit: float, blocking: bool) -> HookOutcome:
        started = time.monotonic()
        done = threading.Event()
        failed: list[str] = []
        self._inc("hooks.run")

        def invoke(fn=fn, owner=owner, done=done, failed=failed) -> None:
            try:
                fn(ev)
            except Exception as error:
                log.exception("хук %s упал на событии %s", owner, event_name)
                failed.append(f"{type(error).__name__}: {error}")
            finally:
                done.set()

        threading.Thread(target=contextvars.copy_context().run,
                         args=(invoke,), name=f"ely-hook-{owner}",
                         daemon=True).start()
        if not done.wait(None if blocking else limit):
            took = time.monotonic() - started
            self._inc("hooks.late")
            log.error("хук %s на событии %s не вернулся за %.1f с — его "
                      "результат потерян, остальные идут дальше",
                      owner, event_name, took)
            return HookOutcome(owner, "late", took)
        self._count_fail(owner, event_name, failed)
        took = time.monotonic() - started
        if failed:
            self._inc("hooks.failed")
        if took > HOOK_SLOW:
            self._inc("hooks.slow")
            log.warning("хук %s на событии %s думал %.1f с — это долго "
                        "для синхронного обработчика", owner, event_name, took)
        return HookOutcome(owner, "failed" if failed else "ok", took, failed[0] if failed else "")

    @staticmethod
    def _merge_hook_event(ev: Event, work: Event) -> None:

        for key, value in work.data.items():
            original = ev.data.get(key)
            if isinstance(original, dict) and isinstance(value, dict):
                original.clear()
                original.update(value)
                ev.data[key] = original
            elif isinstance(original, list) and isinstance(value, list):
                original[:] = value
            elif dataclasses.is_dataclass(original) and type(original) is type(value):
                for item in dataclasses.fields(original):
                    setattr(original, item.name, getattr(value, item.name))
            else:
                ev.data[key] = value
        ev.cancelled, ev.reason = work.cancelled, work.reason

    def emit_sync(self, event_name: str, *, hook_timeout: float | None = None,
                  **data: Any) -> Event:

        ev = Event(event_name, data)
        limit = HOOK_TIMEOUT if hook_timeout is None else float(hook_timeout)
        self._inc(f"event.{event_name}")
        for _prio, owner, fn, blocking in list(self._subs.get(event_name, ())):
            try:
                receipt = HookReceipt()
                work = Event(event_name, copy.deepcopy(ev.data), receipt=receipt)
            except Exception as error:
                self._inc("hooks.uncloneable")
                log.error("хук %s на событии %s пропущен: payload не копируется: %s",
                          owner, event_name, error)
                ev.outcomes.append(HookOutcome(owner, "uncloneable", error=str(error)))
                continue
            outcome = self._run_hook(work, owner, fn, event_name, limit, blocking)
            ev.outcomes.append(outcome)
            if outcome.state == "ok":
                self._merge_hook_event(ev, work)
                receipt.merged = True
            if outcome.state == "ok" and work.cancelled:
                log.info("событие %s отменено хуком %s: %s",
                         event_name, owner, work.reason)
                break
        return ev

    def _notify_invoke(self, context: contextvars.Context, owner: str,
                       fn: Callable, ev: Event) -> None:
        started = time.monotonic()
        failed: list[str] = []
        self._inc("hooks.run")
        try:
            context.run(fn, ev)
        except Exception as error:
            log.exception("уведомление %s упало на событии %s", owner, ev.name)
            failed.append(f"{type(error).__name__}: {error}")
        finally:
            self._notify_slots.release()
        self._count_fail(owner, ev.name, failed)
        if failed:
            self._inc("hooks.failed")
        if time.monotonic() - started > HOOK_SLOW:
            self._inc("hooks.slow")

    def notify(self, event_name: str, **data: Any) -> None:

        self._inc(f"event.{event_name}")
        for _prio, owner, fn, _blocking in list(self._subs.get(event_name, ())):
            context = contextvars.copy_context()
            ev = Event(event_name, copy.deepcopy(data))
            if not self._notify_slots.acquire(blocking=False):
                self._inc("hooks.dropped")
                log.warning("очередь уведомлений полна — %s на %s отброшен",
                            owner, event_name)
                continue
            try:
                with self._notify_lock:
                    if self._closed:
                        self._notify_slots.release()
                        self._inc("hooks.dropped")
                        return
                    if self._notify_executor is None:
                        self._notify_executor = ThreadPoolExecutor(
                            max_workers=NOTIFY_WORKERS, thread_name_prefix="ely-notify-")
                    self._notify_executor.submit(self._notify_invoke, context, owner, fn, ev)
            except Exception:
                self._notify_slots.release()
                raise

    def close(self) -> None:

        with self._notify_lock:
            self._closed = True
            executor, self._notify_executor = self._notify_executor, None
        if executor is not None:
            executor.shutdown(wait=True, cancel_futures=False)

    def _count_fail(self, owner: str, event_name: str,
                    failed: list[str]) -> None:

        key = (owner, event_name)
        with self._fails_lock:
            if not failed:
                self._fails.pop(key, None)
                return
            count = self._fails[key] = self._fails.get(key, 0) + 1
        if count in FAILS_ALARM and event_name != "hook.failed":
            self.notify("hook.failed", owner=owner, event=event_name,
                        count=count, error=failed[0][:300])

    def listeners(self) -> dict[str, list[str]]:
        with self._subs_lock:
            return {e: [o for _p, o, _f, _b in subs] for e, subs in self._subs.items() if subs}
