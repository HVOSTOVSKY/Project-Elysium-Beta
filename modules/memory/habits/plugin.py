"""Track suspected habits, user confirmation and anticipated needs."""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime

from ely.core import quiet
from ely.i18n import tr
from ely.kernel import Context, Manifest, Plugin, Risk, hook, tool

from . import detection as habits

_log = logging.getLogger("ely.habits.plugin")


RECOMPUTE_EVERY = 2 * 3600


ANTICIPATE_TICK = 900


WINDOW_TOLERANCE_H = 3.0


DAILY_PREPARE_CAP = 2


class HabitsPlugin(Plugin):
    manifest = Manifest(
        name="habits", version="0.1.0",
        provides=["service:habits", "hook:turn.end", "hook:prompt.build",
                  "tool:habits", "tool:habit_confirm", "tool:habit_reject",
                  "tool:habit_prepare"],
        description="Привычки человека: гипотезы из эпизодов, подтверждение "
                    "человеком, подготовка к подтверждённым")

    def setup(self, ctx: Context) -> None:
        self.ctx = ctx
        self.store = ctx.store
        self.log = ctx.log
        self.app = None
        raw = getattr(ctx.cfg, "habits", None) or {}
        self.enabled = bool(raw.get("enabled", True))
        self.anticipate = bool(raw.get("anticipate", True))


        self.anticipate_notify = bool(raw.get("anticipate_notify", False))
        self._last_recompute: dict[str, float] = {}
        self._prepared_today: dict[str, list[float]] = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None


    def start(self) -> None:
        if self.enabled and self.anticipate:
            self._thread = threading.Thread(target=self._loop, name="habits",
                                            daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def teardown(self) -> None:
        self.stop()

    def health(self) -> tuple[bool, str]:
        if not self.enabled:
            return True, "выключен ([habits] enabled = false)"
        scopes = self._scopes()
        rows = sum(len(self.store.habits(sc)) for sc in scopes)
        confirmed = sum(len(self.store.habits(sc, status="confirmed"))
                        for sc in scopes)
        note = "предвосхищение включено" if self.anticipate \
            else "предвосхищение выключено"
        return True, f"привычек: {rows}, подтверждено {confirmed}; {note}"

    def _scopes(self) -> list[str]:

        try:
            rows = self.store.db.execute(
                "SELECT DISTINCT scope FROM episodes").fetchall()
            return [str(r["scope"]) for r in rows] or ["default"]
        except Exception as fault:                     # noqa: BLE001 - Use the documented default on failure
            quiet.warn(_log, "plugin._scopes: %s", fault)
            return ["default"]


    @hook("turn.end", priority=90)
    def on_turn_end(self, ev) -> None:

        if not self.enabled:
            return
        scope = str(ev.get("scope") or "default")
        now = time.time()
        if now - self._last_recompute.get(scope, 0) < RECOMPUTE_EVERY:
            return
        self._last_recompute[scope] = now
        try:
            self.recompute(scope, now=now)
        except Exception as error:           # noqa: BLE001

            self.log.warning("пересчёт привычек «%s» сорвался: %s",
                             scope, error)

    def recompute(self, scope: str, *, now: float = 0.0) -> int:

        if not self.enabled:
            return 0
        now = now or time.time()
        rows = self.store.episodes(scope=scope, limit=500)
        found = habits.candidates(rows)
        written = 0
        for cand in found:


            times = self._episode_times(scope, cand) or [cand.first, cand.last]
            hour = habits.mean_hour(times)
            self.store.habits_upsert(
                scope, cand.topic, cand.weekday,
                episode_ids=cand.episode_ids, count=cand.count,
                span_days=cand.span_days, confidence=cand.confidence,
                mean_hour=hour, first_seen=cand.first, updated=now)
            written += 1
        return written

    def _episode_times(self, scope: str, cand: habits.Candidate) -> list[float]:

        try:
            marks = ",".join("?" for _ in cand.episode_ids)
            if not marks:
                return []
            rows = self.store.db.execute(
                f"SELECT created FROM episodes WHERE scope=? AND id IN ({marks})",
                (scope, *cand.episode_ids)).fetchall()
            return [float(r["created"]) for r in rows if r["created"]]
        except Exception as fault:                     # noqa: BLE001
            quiet.warn(_log, "plugin._episode_times: %s", fault)
            return []


    def _loop(self) -> None:
        while not self._stop.wait(ANTICIPATE_TICK):
            try:
                self.tick()
            except Exception as error:         # noqa: BLE001


                self.log.warning("цикл предвосхищения споткнулся: %s", error)

    def tick(self, now: float = 0.0) -> int:

        if not (self.enabled and self.anticipate):
            return 0
        now = now or time.time()
        prepared = 0
        for scope in self._scopes():


            todays = [t for t in self._prepared_today.get(scope, [])
                      if now - t < 86400]
            self._prepared_today[scope] = todays
            if len(todays) >= DAILY_PREPARE_CAP:
                continue
            for row in self.store.habits(scope, status="confirmed"):
                if self._prepare_if_due(scope, row, now):
                    prepared += 1
                    todays.append(now)
                    if len(todays) >= DAILY_PREPARE_CAP:
                        break
        return prepared

    def _prepare_if_due(self, scope: str, row: dict, now: float) -> bool:



        raw_hour = row.get("mean_hour")
        hour = -1.0 if raw_hour is None else float(raw_hour)
        if hour < 0:
            return False


        start, end = habits.expected_window(
            float(row.get("updated") or now), int(row.get("weekday") or 0),
            hour, WINDOW_TOLERANCE_H)
        if not (start <= now <= end):
            return False
        prepared_at = float(row.get("prepared_at") or 0)
        if prepared_at >= start:
            return False
        ctx = self.ctx
        if ctx is None or self._stop.is_set():
            return False
        material = self._gather(scope, row)
        if self.ctx is not ctx or self._stop.is_set():
            return False
        self.store.db.execute(
            "UPDATE habit_candidates SET prepared_at=?, prepared=? WHERE id=? AND scope=?",
            (now, material, int(row.get("id") or 0), scope))
        self.store.db.commit()
        if self.ctx is not ctx or self._stop.is_set():
            return False
        ctx.bus.emit("habits.prepared", scope=scope,
                          topic=str(row.get("topic") or ""),
                          habit_id=int(row.get("id") or 0), window_end=end)
        self.log.info("предвосхищение: «%s» в %s — материал готов "
                      "(окно до %s)", row.get("topic"), scope,
                      datetime.fromtimestamp(end).strftime("%H:%M"))


        if self.anticipate_notify and self.app is not None:
            from ely.kernel.notify import deliver
            deliver(self.app, f"Элиза подготовилась к твоей обычной теме "
                              f"«{row.get('topic')}» — материал уже собран.",
                    kind="info")
        return True

    def _gather(self, scope: str, row: dict) -> str:

        topic = str(row.get("topic") or "")
        found = self.store.search_episodes(topic, limit=4, scope=scope) or []
        if not found:


            try:
                ids = json.loads(str(row.get("episode_ids") or "[]"))
                marks = ",".join("?" for _ in ids) or "0"
                rows = self.store.db.execute(
                    f"SELECT title, outcome FROM episodes WHERE scope=? AND id IN ({marks})",
                    (scope, *ids)).fetchall()
                found = [dict(r) for r in rows]
            except Exception as fault:                 # noqa: BLE001
                quiet.warn(_log, "plugin._gather: %s", fault)
                found = []
        lines = []
        for ep in found:
            title = " ".join(str(ep.get("title") or "").split())[:90]
            outcome = " ".join(str(ep.get("outcome") or "").split())[:60]
            lines.append(f"«{title}»" + (f" — {outcome}" if outcome else ""))
        return "\n".join(lines)[:1500]

    @hook("prompt.build", priority=52)
    def tell_prepared(self, ev) -> None:

        if not (self.enabled and self.anticipate) or ev.get("warm"):
            return
        scope = str(ev.get("scope") or "default")
        now = time.time()
        for row in self.store.habits(scope, status="confirmed"):
            prepared = str(row.get("prepared") or "")
            prepared_at = float(row.get("prepared_at") or 0)
            if not prepared or not prepared_at:
                continue
            raw_hour = row.get("mean_hour")
            if raw_hour is None or float(raw_hour) < 0:
                continue
            hour = float(raw_hour)
            start, end = habits.expected_window(
                float(row.get("updated") or now), int(row.get("weekday") or 0),
                hour, WINDOW_TOLERANCE_H)
            if not (start <= now <= end):
                continue
            heading = tr(self._require_context().cfg.locale, "prompt.habit", topic=row.get("topic"))
            ev.data.setdefault("tail", []).append(f"{heading}\n{prepared}")
            break


    @tool("Show recurring routines by status.", risk=Risk.SAFE, name="habits")
    def habits_view(self, status: str = "") -> str:
        if not self.enabled:
            return "привычки выключены ([habits] enabled = false)"
        scope = self._current_scope()
        rows = self.store.habits(scope, status=status)
        if not rows:
            return ("Пока нет наблюдений достаточной силы: нужны минимум три "
                    "эпизода одной темы в один день недели, разбросанные "
                    "хотя бы по неделе. Это не значит, что привычек нет.")
        names = {"candidate": "гипотеза", "confirmed": "подтверждена",
                 "rejected": "отклонена"}
        lines = ["ПРИВЫЧКИ (наблюдения из истории разговоров):"]
        for row in rows:
            try:
                ids = json.loads(str(row.get("episode_ids") or "[]"))
            except ValueError:
                ids = []
            day = habits.WEEKDAY_DATIVE[int(row.get("weekday"))] \
                if isinstance(row.get("weekday"), int) else "?"
            lines.append(
                f"#{row.get('id')} [{names.get(str(row.get('status')), '?')}] "
                f"тема «{row.get('topic')}» по {day}: "
                f"{row.get('count')} {habits.plural_ru(int(row.get('count') or 0), 'наблюдение', 'наблюдения', 'наблюдений')} "
                f"за {float(row.get('span_days') or 0):.0f} дн., "
                f"уверенность {float(row.get('confidence') or 0):.2f} "
                f"(эпизоды {', '.join(str(i) for i in ids[:5])})")
        lines.append("Гипотеза ≠ факт. Для подтверждения спроси человека и "
                     "вызови habit_confirm; «нет» человека — habit_reject.")
        return "\n".join(lines)

    @tool("Approve a proposed habit by ID after explicit confirmation.", risk=Risk.WRITE)
    def habit_confirm(self, habit_id: int) -> str:
        if not self.enabled:
            return "привычки выключены"
        row = self.store.habit(int(habit_id), scope=self._current_scope())
        if row is None:
            return f"нет гипотезы #{habit_id}"
        if str(row.get("status")) == "rejected":
            return (f"привычка #{habit_id} была отклонена человеком. "
                    "Передумал — пусть скажет прямо, и тогда подтверди")
        self.store.habit_set_status(int(habit_id), "confirmed",
                                    when=time.time(), scope=self._current_scope())
        day = habits.WEEKDAY_DATIVE[int(row.get("weekday"))] \
            if isinstance(row.get("weekday"), int) else "?"
        return (f"привычка #{habit_id} подтверждена: тема «{row.get('topic')}» "
                f"по {day}. Теперь к ней можно готовиться заранее "
                f"(предвосхищение), но первой тему не начинай.")

    @tool("Reject a proposed habit by ID when the user declines it.",
          risk=Risk.WRITE)
    def habit_reject(self, habit_id: int) -> str:
        if not self.enabled:
            return "привычки выключены"
        if not self.store.habit(int(habit_id), scope=self._current_scope()):
            return f"нет гипотезы #{habit_id}"
        self.store.habit_set_status(int(habit_id), "rejected",
                                    when=time.time(), scope=self._current_scope())
        return (f"гипотеза #{habit_id} отклонена и больше не предложится. "
                "Совпадения случаются — это честный исход статистики.")

    @tool("Prepare the proposed routine for review before enabling it.", risk=Risk.WRITE)
    def habit_prepare(self, habit_id: int) -> str:
        if not self.enabled:
            return "привычки выключены"
        row = self.store.habit(int(habit_id), scope=self._current_scope())
        if row is None:
            return f"нет привычки #{habit_id}"
        if str(row.get("status")) != "confirmed":
            return (f"#{habit_id} ещё не подтверждена человеком — готовиться "
                    "к гипотезе преждевременно")
        material = self._gather(str(row.get("scope") or "default"), row)
        self.store.db.execute(
            "UPDATE habit_candidates SET prepared_at=?, prepared=? WHERE id=? AND scope=?",
            (time.time(), material, int(habit_id), self._current_scope()))
        self.store.db.commit()
        return material or "по теме пока нет эпизодов в памяти"


    @staticmethod
    def _current_scope() -> str:
        from ely.core.scope import current_scope
        return current_scope()
