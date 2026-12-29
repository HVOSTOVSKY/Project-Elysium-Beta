"""Manage long-running assignments with resource limits and completion checks."""

from __future__ import annotations

import json
import time
from pathlib import Path

from ely.core.scope import current_scope, current_session
from ely.core.studio_store import atomic_write
from ely.i18n import pack
from ely.kernel import Context, Manifest, Plugin, Risk, hook, tool

from .execution import ExecutionMixin
from .project_quality import ProjectQualityMixin
from .routing import HANDOFF, needs_coder

FAILURE_GATE = 2
WARN_AT = 0.75

REMIND_EVERY = 8

STUCK_AFTER = 3

class GoalsPlugin(ProjectQualityMixin, ExecutionMixin, Plugin):
    _reminder_goal: int | None = None
    manifest = Manifest(name="goals", version="0.1.0",
                        provides=["tool:goal_start", "tool:goal_status",
                                  "hook:turn.end", "hook:tool.post", "service:goals"])

    def setup(self, ctx: Context) -> None:
        self.ctx = ctx
        self.log = ctx.log
        self.store = ctx.store
        from .projects import Projects
        self.projects = Projects(self.store)
        self.app = None
        self.setup_execution()
        self._since_reminder = 0

        self._stuck = 0
        self._last_done = -1

    def teardown(self) -> None:
        super().teardown()
        self.stop()

    def health(self) -> tuple[bool, str]:
        active = self._active()
        return True, (f"идёт: {active['title']}" if active else "активных целей нет")

    def control_work(self, owner: int | None, data: dict) -> dict:
        key = data.get('id')
        action = str(data.get('action') or '')
        expected = str(data.get('status') or '')
        if type(key) is not int or not 0 < key < 2**63:
            raise ValueError('Неверный номер поручения')
        if action == 'resume' and (self.app is None or not self.app.llm.health()[0]):
            raise ValueError('Сначала подними модель. Поручение осталось без изменений.')
        row = self.work.control(owner, key, action, expected, completion_gap=self._completion_gap)
        if action == 'resume':
            queued = False
            try:
                recovery = getattr(self, '_recovery', None)
                if recovery is not None:
                    queued = recovery.route(row)
            finally:
                if not queued:
                    with self.work.db.transaction('отказ очереди поручения'):
                        self.work.db.execute("UPDATE goals SET status=? WHERE id=? AND status='active' "
                                             "AND work_token=''", (expected, key))
            if not queued:
                raise ValueError('Исходный чат занят или недоступен. Попробуй позже.')
        elif expected == 'active':
            self._require_context().bus.emit_sync('work.interrupt', session=row['work_session'], work_id=key)
        if action != 'delete':
            self._write_plan(key)
        messages = {'pause': 'Поручение на паузе', 'resume': 'Продолжение поставлено в очередь',
                    'finish': 'Отмечено выполненным', 'cancel': 'Поручение закрыто',
                    'delete': 'Поручение удалено из списка'}
        return {'result': messages[action]}

    def start_internal(self, title: str, steps: list[str], *, scope: str,
                       intention_id: int | None, budget_steps: int, done_when: str,
                       note_scopes: tuple[str, ...] = ()) -> dict:
        """Serve the initiative engine without inheriting another caller's scope."""
        return self.projects.start(title, steps, scope=scope, intention_id=intention_id,
                                   budget_steps=budget_steps, done_when=done_when,
                                   note_scopes=note_scopes)

    @tool("Start a multi-step assignment with a title, newline-separated verifiable steps, a step "
          "budget and completion criteria. Reuse an active task.", risk=Risk.WRITE)
    def goal_start(self, title: str, steps: str, budget_steps: int = 40,
                   scope: str = "", done_when: str = "") -> str:
        scope = current_scope()
        if active := self._active(scope):
            return (f"Уже идёт цель «{active['title']}» "
                    f"({active['spent_steps']}/{active['budget_steps']} шагов). "
                    f"Заверши её через goal_finish или откажись через "
                    f"goal_abandon, прежде чем начинать новую.")

        parts = [s.strip(" -–—*") for s in steps.replace(";", "\n").splitlines()]
        parts = [p for p in parts if p]
        if len(parts) < 2:
            return ("Нужен план хотя бы из двух пунктов. Один пункт — это "
                    "обычная задача, для неё цель заводить незачем.")
        if len(parts) > 12:
            return "Больше двенадцати пунктов — это не план, а список желаний."

        now = time.time()
        completion = (done_when.strip() or
                      "Все пункты закрыты и указанные проверки прошли.")
        goal_id = int(self.store.db.execute(
            "INSERT INTO goals(title,scope,status,budget_steps,done_when,created,updated) "
            "VALUES (?,?,'active',?,?,?,?)",
            (title.strip(), scope, max(4, int(budget_steps)), completion,
             now, now)).lastrowid)
        plan_path = self._plan_dir() / f"goal-{goal_id}.md"
        self.store.db.execute("UPDATE goals SET plan_path=? WHERE id=?",
                              (str(plan_path), goal_id))
        for n, text in enumerate(parts, 1):
            self.store.db.execute(
                "INSERT INTO goal_steps(goal_id,n,text,status,ts) "
                "VALUES (?,?,?,'todo',?)", (goal_id, n, text, now))
        self.store.db.commit()
        self._write_plan(goal_id)

        plan = "\n".join(f"  {n}. {p}" for n, p in enumerate(parts, 1))
        return (f"Цель #{goal_id}: {title}\n{plan}\n\n"
                f"Готово, когда: {completion}\nПлан-файл: {plan_path}\n\n"
                f"Бюджет: {max(4, int(budget_steps))} шагов. Скажи это "
                f"пользователю и берись за первый пункт. После каждого — "
                f"goal_step_done, и обязательно проверка, если это код.")

    @tool("Read the active assignment, completed work and current blockers before continuing.")
    def goal_status(self) -> str:
        goal = self._active(current_scope())
        if goal is None:
            recent = self.store.db.execute(
                "SELECT title,status,updated FROM goals "
                "WHERE scope=? AND status!='trashed' AND (work_session='' OR work_session=?) ORDER BY updated DESC LIMIT 3",
                (current_scope(), current_session())).fetchall()
            if not recent:
                return "целей не было"
            return "активных целей нет. Последние:\n" + "\n".join(
                f"  {r['title']} — {r['status']}" for r in recent)

        steps = self._steps(goal["id"])
        lines = [f"Цель #{goal['id']}: {goal['title']}",
                 f"Готово, когда: {goal['done_when']}",
                 f"План-файл: {goal['plan_path']}",
                 f"Шагов потрачено: {goal['spent_steps']}; "
                 + (f"бюджет {goal['budget_steps']}" if goal['budget_steps'] else "без суммарного потолка")
                 + (f", провалов подряд: {goal['failures']}" if goal["failures"] else "")]
        quality = json.loads(goal.get("work_quality") or "{}")
        if needs_coder(quality):
            lines.append(HANDOFF)
        elif changed := quality.get("coder_changed"):
            lines.append("Изменения кодера: " + ", ".join(changed))
        if blueprint := quality.get("blueprint"):
            lines.append(f"Решения после исследования: {blueprint}")
        if goal.get('work_request'):
            lines.extend([f"Просьба и уточнения: {goal['work_request']}", f"Контрольная точка: {goal['work_checkpoint']}"])
        for s in steps:
            mark = {"done": "✓", "failed": "✗", "todo": "·"}[s["status"]]
            lines.append(f"  {mark} {s['n']}. {s['text']}"
                         + (f" — {s['note']}" if s["note"] else ""))
        left = [s for s in steps if s["status"] != "done"]
        lines.append(f"\nДальше: {left[0]['text']}" if left
                     else "\nВсе пункты закрыты — можно goal_finish.")
        return "\n".join(lines)

    @tool("Mark step n complete only after checking the outcome. Record the evidence in note.", risk=Risk.WRITE)
    def goal_step_done(self, n: int, note: str = "") -> str:
        return self._close_step(n, note, ok=True)

    @tool("Record a failed step with the cause and remaining work. Do not mark it complete.", risk=Risk.WRITE)
    def goal_step_failed(self, n: int, note: str = "") -> str:
        return self._close_step(n, note, ok=False)

    def _after_steps(self, goal: dict) -> str:
        if not goal.get('work_session'):
            return 'All steps are complete. Call goal_finish.'
        return self._completion_gap(goal) or 'Give the final response. The assignment will close automatically.'

    def _close_step(self, n: int, note: str, ok: bool) -> str:
        goal = self._active(current_scope())
        if goal is None:
            return "активной цели нет"
        state: dict = next((s for s in getattr(self, '_work_turns', {}).values() if s['id'] == goal['id']), {})
        if ok and goal.get('work_pending') and state.get('confirmed_action') != goal['work_pending']:
            return 'Результат действия неизвестен. Сначала прочти фактический результат и вызови goal_action_checked.'
        row = self.store.db.execute(
            "SELECT * FROM goal_steps WHERE goal_id=? AND n=?",
            (goal["id"], int(n))).fetchone()
        if row is None:
            return f"в плане нет пункта {n}"
        if row["status"] != "todo" and not (goal.get("work_session") and row["status"] == "failed"):
            return f"пункт {n} уже отмечен: {row['status']}"

        self.store.db.execute(
            "UPDATE goal_steps SET status=?, note=?, ts=? WHERE id=?",
            ("done" if ok else "failed", note[:400], time.time(), row["id"]))
        failures = 0 if ok else goal["failures"] + 1
        spent = goal["spent_steps"] + 1
        self.store.db.execute(
            "UPDATE goals SET spent_steps=?, failures=?, updated=? WHERE id=?",
            (spent, failures, time.time(), goal["id"]))
        if ok and goal.get('work_session'):
            self.store.db.execute("UPDATE goals SET work_pending='' WHERE id=?", (goal['id'],))
        self.store.db.commit()
        self._require_context().bus.emit("goal.step", goal=goal["title"], n=n, ok=ok, note=note)
        self._write_plan(goal["id"])

        if not goal.get("work_session") and failures >= FAILURE_GATE:
            self.store.db.execute(
                "UPDATE goals SET status='blocked', note=? WHERE id=?",
                (f"{failures} провала подряд на пункте {n}", goal["id"]))
            self.store.db.commit()
            self._write_plan(goal["id"])
            return (f"СТОП: {failures} провала подряд. Дальше идти нельзя — "
                    f"это уже не работа, а накопление дрейфа. Расскажи "
                    f"человеку, что именно не вышло и что ты пробовала, "
                    f"и спроси, как быть.")
        if goal["budget_steps"] > 0 and spent >= goal["budget_steps"]:
            self.store.db.execute(
                "UPDATE goals SET status='blocked', note='бюджет исчерпан' "
                "WHERE id=?", (goal["id"],))
            self.store.db.commit()
            self._write_plan(goal["id"])
            return (f"СТОП: бюджет в {goal['budget_steps']} шагов исчерпан. "
                    f"Подведи итог: что сделано, что осталось, сколько ещё "
                    f"примерно нужно. Решать человеку.")

        left = [s for s in self._steps(goal["id"]) if s["status"] != "done"]
        if ok and goal.get('work_session'):
            goal['work_pending'] = ''
        tail = f"Дальше: {left[0]['text']}" if left else self._after_steps(goal)
        warn = ""
        if goal["budget_steps"] > 0 and spent >= goal["budget_steps"] * WARN_AT:
            warn = (f"\n⚠ Потрачено {spent} из {goal['budget_steps']} шагов — "
                    f"предупреди человека, что бюджет к концу.")
        return (f"Пункт {n} — {'сделан' if ok else 'провален'}. "
                f"Потрачено {spent}/{goal['budget_steps']}.\n{tail}{warn}")

    def _completion_gap(self, goal: dict) -> str:
        """Apply the same checks to goal_finish and automatic acceptance of the final answer."""
        steps = self._steps(goal["id"])
        if goal.get("work_session") and not steps:
            return "У поручения нет шагов для проверки."
        undone = [s for s in steps if s["status"] != "done"]
        if undone:
            if goal.get('work_session'):
                return (f"Ещё не всё: пункт {undone[0]['n']} — {undone[0]['text']}. "
                        "Продолжай работу и проверь результат перед goal_step_done.")
            return (f"Ещё не всё: остались пункты "
                    f"{', '.join(str(s['n']) for s in undone)}. "
                    f"Либо закрой их, либо честно скажи, что не вышло, "
                    f"и заверши через goal_abandon.")
        if missing := self._quality_missing(goal):
            return pack(self.work.locale)["work"]["project_pending"] + ' ' + missing
        if goal.get('work_unread'):
            return 'Сначала разбери полученное уточнение.'
        if goal.get('work_pending'):
            return 'Проверь результат последнего действия чтением файла или диффа и вызови goal_action_checked.'
        return ''

    @tool("Finish a verified assignment. State the result and checks. Resolve outstanding review "
          "items first.", risk=Risk.WRITE)
    def goal_finish(self, note: str = "") -> str:
        goal = self._active(current_scope())
        if goal is None:
            return "активной цели нет"
        if missing := self._completion_gap(goal):
            return missing
        state = next((s for s in getattr(self, '_work_turns', {}).values() if s['id'] == goal['id']), None)
        if state:
            return 'Пункты готовы. Закрытие поручения — после итоговой проверки ответа и уточнений.'
        self.store.db.execute(
            "UPDATE goals SET status='done', note=?, updated=? WHERE id=?",
            (note[:400], time.time(), goal["id"]))
        self.store.db.commit()
        self._write_plan(goal["id"])
        return f"Цель «{goal['title']}» закрыта за {goal['spent_steps']} шагов."

    @tool("Abandon the current assignment only when requested. Record the reason.", risk=Risk.WRITE)
    def goal_abandon(self, reason: str = "") -> str:
        goal = self._active(current_scope())
        if goal is None:
            return "активной цели нет"
        self.store.db.execute(
            "UPDATE goals SET status='abandoned', note=?, updated=? WHERE id=?",
            (reason[:400], time.time(), goal["id"]))
        self.store.db.commit()
        self._write_plan(goal["id"])
        return f"Цель «{goal['title']}» закрыта как несостоявшаяся: {reason}"

    @hook("turn.start", priority=8)
    def inject_plan(self, ev) -> None:
        """Restore the short objective after context compression and at each new turn."""
        scope = str(ev.get("scope") or "") or current_scope()
        goal = self._active(scope, str(ev.get("session") or ""))
        if goal is None:
            return
        if goal.get('work_session') and ev.get('work_id') != goal['id']:
            return
        ev.data["text"] = self._card(goal) + str(ev.get("text") or "")

    @hook("tool.post", priority=90)
    def remind_inside_turn(self, ev) -> None:

        goal = self._active(str(ev.get("scope") or "") or current_scope(), str(ev.get("session") or ""))
        goal_id = goal["id"] if goal is not None else None
        if self._reminder_goal != goal_id:
            self._reminder_goal = goal_id
            self._stuck = self._since_reminder = 0
            self._last_done = -1
        if goal is None:
            return
        if goal.get('work_session'):
            state = self._work_turns.get(str(ev.get('turn_id')))
            if state and state['id'] == goal['id']:
                ev.data['result'] = str(ev.get('result') or '') + '\n' + self._card(goal, short=True)
            return
        self._since_reminder += 1
        if self._since_reminder < REMIND_EVERY:
            return
        self._since_reminder = 0

        done = sum(1 for s in self._steps(goal["id"]) if s["status"] == "done")
        if done > self._last_done:
            self._last_done, self._stuck = done, 0
        else:
            self._stuck += 1

        text = str(ev.get("result") or "")
        if self._stuck >= STUCK_AFTER:
            ev.data["result"] = text + (
                f"\n\n[Goal #{goal['id']} «{goal['title']}» has made no progress in "
                f"{self._stuck * REMIND_EVERY} calls. Completed {done} of {len(self._steps(goal['id']))}. "
                "Call goal_finish only if completion is verified. Otherwise explain the blocker "
                "and ask the user for a decision. Do not silently switch tasks or abandon the goal.]")
            return
        ev.data["result"] = text + "\n\n" + self._card(goal, short=True) \
            + self._divergence(goal)

    def _divergence(self, goal) -> str:

        path = Path(goal["plan_path"] or "")
        if not path.is_file():
            return ""
        try:
            marked = path.read_text(encoding="utf-8").count("- [x]")
        except OSError:
            return ""
        done = sum(1 for s in self._steps(goal["id"])
                   if s["status"] == "done")
        if marked <= done:
            return ""
        return (f"\n[The plan file shows {marked} checked steps. Only {done} are recorded. "
                "The file is generated. Use goal_step_done(n) for each verified step.]")

    def _card(self, goal, short: bool = False) -> str:
        """Summarize the next action and remaining work on one line."""
        steps = self._steps(goal["id"])
        todo = next((s for s in steps if s["status"] != "done"), None)
        done = sum(1 for s in steps if s["status"] == "done")
        if not todo and goal.get('work_session'):
            return f"[Goal #{goal['id']} · {done}/{len(steps)} complete. {self._after_steps(goal)}]\n"
        left = max(0, goal["budget_steps"] - goal["spent_steps"])
        quality = self._quality_missing(goal)
        budget = f"{left} steps left" if goal["budget_steps"] else "no overall step limit"
        action = todo["text"] if todo else "finish the goal"
        if short:
            details = (quality + " · " if quality else "") + budget
            return (f"[Goal #{goal['id']} · {done}/{len(steps)} complete · "
                    f"Next · {action} · {details}]")
        return (f"[Active plan #{goal['id']} · {goal['title']}\n"
                f"Completion criteria · {goal['done_when']}\n"
                f"Next · {action}\nFile · {goal['plan_path']}]\n")

    @hook("turn.end", priority=75)
    def remind(self, ev) -> None:
        """Tell the user which check is blocking the assignment."""
        scope = str(ev.get("scope") or "") or current_scope()
        if scope == "will":
            return
        goal = self.store.db.execute(
            "SELECT * FROM goals WHERE status='blocked' AND scope=? "
            "AND (work_session='' OR work_session=?) ORDER BY updated DESC LIMIT 1", (scope, str(ev.get("session") or ""))
        ).fetchone()
        if goal is None:
            return
        turn = ev.get("turn")
        if turn is None or not getattr(turn, "text", ""):
            return
        if turn.text == goal["note"] or "СТОП" in turn.text or goal["title"] in turn.text:
            return
        turn.text += (f"\n\n<i>Цель «{goal['title']}» остановлена: "
                      f"{goal['note']}. Нужно твоё решение.</i>")

    def _plan_dir(self) -> Path:
        path = Path(self._require_context().cfg.paths.home) / "plans"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def save_blueprint(self, plan: str) -> None:
        from .quality import Quality
        row = self.work.current(current_session(), current_scope())
        if not row:
            return
        quality = Quality(self.work, row['id'])
        value = quality.load()
        if value.get('blueprint') != plan:
            value['blueprint'] = plan
            value.pop('review', None)
            quality.save(value)
            self._write_plan(row['id'])

    def _write_plan(self, goal_id: int) -> None:
        goal = self.store.db.execute("SELECT * FROM goals WHERE id=?",
                                     (goal_id,)).fetchone()
        if goal is None:
            return
        steps = self._steps(goal_id)
        labels = pack(getattr(self._require_context().cfg, "locale", "en"))["work"]
        limit = goal["budget_steps"] or labels["unlimited"]
        lines = [
            f"# {goal['title']}", "",
            "<!-- This plan is generated from the database. Local edits will be lost. -->",
            f"> {labels['plan_help']}", "",
            f"{labels['status']} **{goal['status']}**",
            f"{labels['criteria']} · {goal['done_when']}",
            f"{labels['budget']} · {goal['spent_steps']}/{limit}", "",
            f"## {labels['plan']}",
        ]
        for step in steps:
            mark = "x" if step["status"] == "done" else " "
            suffix = f" — {step['note']}" if step["note"] else ""
            lines.append(f"- [{mark}] {step['n']}. {step['text']}{suffix}")
        if blueprint := json.loads(goal["work_quality"] or "{}").get("blueprint"):
            lines.extend(["", "## " + labels["research_decisions"], blueprint])
        if goal["note"]:
            lines.extend(["", "## " + labels["outcome"], goal["note"]])
        path = Path(goal["plan_path"] or self._plan_dir() / f"goal-{goal_id}.md")
        atomic_write(path, "\n".join(lines) + "\n")

    def _active(self, scope: str | None = None, session: str | None = None):
        scope = current_scope() if scope is None else scope
        session = current_session() if session is None else session
        row = self.store.db.execute(
            "SELECT * FROM goals WHERE status='active' AND scope=? "
            "AND (work_session='' OR work_session=?) "
            "ORDER BY (work_session<>'') DESC,created DESC LIMIT 1", (scope, session)
        ).fetchone()
        return dict(row) if row else None

    def _steps(self, goal_id: int) -> list[dict]:
        return [dict(r) for r in self.store.db.execute(
            "SELECT * FROM goal_steps WHERE goal_id=? ORDER BY n", (goal_id,))]
