"""Plan and resume assignments, keeping them open across conversational replies."""
from __future__ import annotations

import hashlib
import json
import time

from ely.core.announcements import pending_tool, printed_receipt
from ely.core.llm import LLMError
from ely.core.panel_history import visible_text
from ely.core.panel_session import history_rows
from ely.core.personal import owner_scopes, private_chat
from ely.core.scope import current_scope, current_session
from ely.i18n import pack, profile_locale, response_language
from ely.kernel import Risk, hook, tool

from .routing import (
    CODER_ROUTES,
    HANDOFF,
    blocked_write,
    needs_coder,
    project_route,
    stop_status,
)
from .work_store import WorkStore, validate_plan

PLANNER = """Classify the owner's latest message in context. Return JSON only. You cannot execute actions.
Use kind work for an assigned action, chat for a question or discussion, cancel to abandon the assignment,
pause to preserve it for later (including a technical pause), and resume only for an explicit continuation.
Quotes, logs, hypotheses and suggestions do not authorize work.
For work, provide 1–12 verifiable steps, all requirements and an observable done_when outcome.
Treat a refinement to an active task as cumulative. Preserve earlier constraints.
Choose workflow simple for short tasks. For engineering plan requirements, architecture, implementation in
parts, lint, type checks, tests and independent review. For presentation (HTML decks, websites and visual
deliverables) plan audience and purpose, content, editing, design, architecture, build, browser checks and review.
Match the plan to the work. A substantial project needs more than loading a skill.
Choose code_route implementation for new features, applications, modules, major rewrites and complete HTML
decks or sites, including one-file builds. Eliza researches, designs, prepares specifications and reviews.
A separate coder implements. Use local for minor edits, labels, settings, individual tests, small scripts or
tasks with no implementation. Inventing a story locally does not make its HTML implementation local.
Use complex for difficult algorithms, concurrency, compatible migrations, coupled contracts or persistent
failures after verified fixes. Even a one-function race can be complex. Investigate uncertainty first.
Honor explicit routing instructions. A request to avoid switching means local. An explicit request to use
a coder means explicit. For implementation, complex and explicit choose engineering or presentation.
For non-work kinds return code_route local, workflow simple, empty title and done_when, empty steps and requirements.
Preserve schema identifiers. Write human-readable fields in """
SCHEMA = {'type': 'object', 'additionalProperties': False, 'properties': {
    'kind': {'type': 'string', 'enum': ['work', 'chat', 'cancel', 'pause', 'resume']},
    'code_route': {'type': 'string', 'enum': ['local', *CODER_ROUTES]},
    'workflow': {'type': 'string', 'enum': ['simple', 'engineering', 'presentation']},
    'title': {'type': 'string'}, 'steps': {'type': 'array', 'items': {'type': 'string'}},
    'requirements': {'type': 'array', 'items': {'type': 'string'}}, 'done_when': {'type': 'string'}},
    'required': ['kind', 'workflow', 'code_route', 'title', 'steps', 'requirements', 'done_when']}
TOOLS = ['goal_status', 'goal_step_done', 'goal_step_failed', 'goal_finish', 'goal_abandon', 'goal_action_checked',
         'goal_project_stage', 'goal_project_check', 'goal_project_review']

class ExecutionMixin:
    def setup_execution(self):
        from .recovery import telegram_session

        self.work = WorkStore(self.store, locale=profile_locale(self.ctx.cfg),
                              telegram_session=lambda owner: telegram_session(self.app, owner))
        self._work_turns = {}

    def start(self):
        from .recovery import Recovery
        ctx = self._require_context()
        current = getattr(self, "_recovery", None)
        if current is not None and not current.stop_event.is_set():
            return
        worker = Recovery(self)
        if self.ctx is not ctx or getattr(self, "_recovery", None) is not current:
            return
        self._recovery = worker
        if self.ctx is ctx:
            worker.start()
        else:
            worker.stop()

    def stop(self):
        if recovery := getattr(self, '_recovery', None):
            recovery.stop()

    def _work_eligible(self, ev):
        session, scope = str(ev.get('session') or ''), str(ev.get('scope') or '')
        if ev.get("role") != "admin" or str(ev.get("text") or "").startswith("[Служебно:"):
            return False
        if ev.get("work_origin") == "telegram":
            if scope != private_chat(self.app, "owner_work_chat"):
                return False
            channel = self.app.registry.channels.get("telegram")
            turn = channel.active_turn.get() if channel else None
            return bool(turn and session and session == turn.session)
        if session == "web-local":
            from .recovery import owner_panel

            direct = (
                not ev.get("work_origin") and not ev.get("recover_work_id")
                and scope == "web:local"
            )
            return (direct or ev.get("work_origin") == "web") and owner_panel(self.app, scope) is not None
        return scope in owner_scopes(self.app) and session == scope

    def _planning_history(self, ev):
        # Linked Telegram turns keep their own work queue but use the panel journal.
        session = ev.get("history_id") or ev.get("session")
        scope = ev.get("history_scope") or ev.get("scope")
        if session == "web-local":
            rows = history_rows(self.store, session, "web:local", scope, 18)
        else:
            rows = self.store.db.execute(
                "SELECT role,content,payload FROM messages WHERE session_id=? "
                "AND role IN ('user','assistant') ORDER BY id DESC LIMIT 18",
                (session,),
            ).fetchall()
        history = []
        for row in rows:
            if text := visible_text(row[0], row[1], row[2]):
                history.append({"role": row[0], "content": text[-2000:]})
                if len(history) == 6:
                    break
        return list(reversed(history))

    @hook('turn.start', priority=7)
    def prepare_execution(self, ev):
        ctx = self._require_context()
        if not self._work_eligible(ev):
            if ev.get('recover_work_id'):
                ev.cancel('изменились права или сессия поручения')
                ev.data['reply'] = 'Поручение не возобновлено: проверь исходный канал и права.'
            return
        session, scope = str(ev.get('session')), str(ev.get('scope'))
        existing = self.work.current(session, scope, statuses=('active', 'paused', 'blocked'))
        recovered = ev.get('recover_work_id')
        if recovered:
            existing = self.work.get(recovered)
            if not (existing.get('work_session') == session and existing.get('scope') == scope
                    and existing.get('status') == 'active' and existing.get('work_origin') == ev.get('work_origin')):
                ev.cancel('восстановление не соответствует исходному поручению')
                ev.data['reply'] = 'Поручение не возобновлено: канал, сессия или состояние изменились.'
                return
            decision = {'kind': 'resume'}
        else:
            try:
                decision = self.app.llm.chat_json(
            [{'role': 'system', 'content': PLANNER + response_language(ctx.cfg)}, *self._planning_history(ev),
             {'role': 'user', 'content': json.dumps({'request': ev.get('text'),
                'current': {k: existing.get(k) for k in ('title', 'status', 'work_request', 'work_requirements')}},
                ensure_ascii=False)}], SCHEMA, max_tokens=1800, deadline=time.monotonic() + 120)
            except (LLMError, AttributeError):
                decision = None
        if self.ctx is not ctx:
            ev.cancel("Goals plugin was unloaded during planning")
            return
        if not isinstance(decision, dict) or decision.get('kind') not in ('chat', 'cancel', 'pause', 'resume', 'work') or (decision.get('kind') == 'work' and not validate_plan(decision)):
            ev.cancel('не удалось получить полный план')
            ev.data['reply'] = 'Не удалось составить полный план: поручение не запущено. Попробуй повторить запрос.'
            return
        kind = decision.get('kind')
        if kind == 'chat' or (kind in ('cancel', 'pause', 'resume') and not existing):
            return
        if kind in ('cancel', 'pause', 'resume'):
            with self.work.db.transaction('сверка поручения после планирования'):
                fresh = self.work.get(existing['id'])
                other = self.work.current(session, scope)
                if (not fresh or fresh['status'] != existing['status'] or fresh['updated'] != existing['updated']
                        or (kind == 'resume' and other and other['id'] != existing['id'])):
                    ev.cancel('поручение изменилось')
                    ev.data['reply'] = 'Поручение уже изменилось. Проверь список поручений.'
                    return
                if kind == 'resume':
                    self.work.db.execute("UPDATE goals SET status='active' WHERE id=?", (existing['id'],))
                else:
                    self.work.db.execute("UPDATE goals SET status=?,work_token='',work_lease=0 WHERE id=?",
                                         (stop_status(kind, str(ev.get('text'))), existing['id']))
            if kind != 'resume':
                self._write_plan(existing['id'])
                return
        elif kind == 'work' and validate_plan(decision):
            if existing and existing['status'] != 'active':
                existing = {}
            if not existing:
                existing = self.work.create(session, scope, str(ev.get('text') or ''), decision,
                                            origin=str(ev.get('work_origin') or 'web'))
            else:
                self.work.amend(existing['id'], str(ev.get('text') or ''), decision)
        else:
            return
        if not existing:
            return
        if existing.get('work_unread'):
            unread = existing['work_unread']
            self.work.amend(existing['id'], unread, {'kind': 'work', 'title': existing['title'],
                'done_when': existing['done_when'], 'requirements': [unread], 'steps': ['Разобрать принятое уточнение: ' + unread[:900]]})
            self.work.db.execute("UPDATE goals SET work_unread='' WHERE id=?", (existing['id'],))
            self.work.db.commit()
        token = self.work.claim(existing['id'], session, scope)
        if not token:
            ev.cancel('поручение уже выполняется')
            ev.data['reply'] = 'Эта задача уже выполняется; уточнение можно передать в текущую работу.'
            return
        self._work_turns[str(ev.get('turn_id'))] = {'id': existing['id'], 'token': token,
            'session': session, 'scope': scope, 'activity': 0, 'last_activity': -1, 'idle': 0, 'seen': set()}
        ev.data['work_id'] = existing['id']
        if kind == 'resume' and printed_receipt(existing.get('work_pending')):
            self.work.pending(existing['id'], token, '')
        quality = self._route_project(ev, existing['id'], resume=kind == 'resume')
        if ev.cancelled:
            return
        request = str(ev.get('text') or '')
        ev.data['text'] = request + (
            '\n[Поручение зарегистрировано. Работай до выполнения ВСЕХ требований. '
            'Прочти goal_status; закрывай пункты с проверкой через goal_step_done. Если неизвестен результат прежнего действия, прочти файл/дифф и вызови goal_action_checked. '
            'Промежуточная короткая реплика будет отправлена как прогресс, после неё продолжай. '
            'После проверок дай итог с результатом. Поручение закроется автоматически. '
            'Нет суммарного потолка инструментов. '
            'Не выводи внутренние размышления; сообщай только находки и этапы.]')
        self._require_context().bus.emit('tools.activate', names=TOOLS, session=session, scope=scope)
        self._write_plan(existing['id'])
        workflow = quality.get('workflow')
        if workflow in ('engineering', 'presentation'):
            ev.data['text'] += '\n[Проект: сначала skill_load("project-workflow"). Качество подтверждают goal_project_stage/check/review; текстовые отметки шагов их не заменяют.]'

    def _route_project(self, ev, key, *, resume=False):
        client = getattr(self.app, "clients", {}).get("code")
        profile = (getattr(self.ctx.cfg, "router", {}) or {}).get("coder_profile")
        models = self.app.registry.services.get("models")
        configured = client is not None or bool(profile and profile in getattr(models, "profiles", {}))
        name = getattr(getattr(client, "cfg", None), "name", None)
        available = (configured and "delegate_to_coder" in self.app.registry.tools
                     and getattr(self.app.registry.plugins.get("sandbox"), "instance", None) is not None)
        quality = project_route(
            self.work, key, str(ev.get("text") or ""), configured=available,
            resume=resume, profiles=(name,) if client is not None else (profile,),
        )
        if not available and quality.get("code_route") == "explicit" and needs_coder(quality):
            reason = pack(profile_locale(self.ctx.cfg))["work"]["coder_unavailable"]
            state = self._work_turns.get(str(ev.get("turn_id")))
            if state and state["id"] == key:
                self.work.release(key, state["token"], "blocked", reason)
                self._write_plan(key)
            if ev.name == "turn.start":
                self._work_turns.pop(str(ev.get("turn_id")), None)
                ev.cancel(reason)
                ev.data["reply"] = reason
            else:
                ev.data["stop"] = True
            return quality
        if available and quality.get('workflow') in ('engineering', 'presentation'):
            if ev.get('session') and quality.get('code_route') in CODER_ROUTES:
                self.ctx.bus.emit('tools.activate', names=['delegate_to_coder'],
                                  session=ev.get('session'), scope=ev.get('scope') or current_scope())
            if ev.name == 'turn.start':
                self._coder_instructions(ev, quality)
        return quality

    def _coder_instructions(self, ev, quality):
        if quality.get('code_route') not in CODER_ROUTES:
            ev.data['text'] += '\n[Выполни и проверь правки сама без переключения модели.]'
            return
        if not needs_coder(quality):
            ev.data['text'] += '\n[The coder has made changes. Check the result and delegate only outstanding substantial work.]'
            return
        ev.data['text'] += ('\n[Handle research, content, design, specification, architecture and acceptance. '
                            'Register brief, then content and design for presentations, then architecture. '
                            'Delegate implementation in coherent parts through delegate_to_coder(goal, target_files, '
                            'context_files), even for one HTML file. Provide technical requirements, acceptance '
                            'criteria, relative paths and necessary documents only. Exclude chat, memory, persona, '
                            'personal data and secrets. Wait for the result and inspect the diff. Fix small issues '
                            'locally. Register implementation, run goal_project_check and goal_project_review. '
                            'Report a refusal or failure without bypassing the delegation requirement.]')

    @hook('work.received', priority=7)
    def received_execution(self, ev):
        state = next((s for s in self._work_turns.values() if s['id'] == ev.get('work_id')
                      and s['session'] == ev.get('session') and s['scope'] == ev.get('scope')), None)
        if state:
            state['ready'] = False
            self.work.db.execute("UPDATE goals SET work_request=work_request||?,work_unread=work_unread||?,work_checkpoint=? WHERE id=?",
                ('\nПринято уточнение: ' + str(ev.get('text')), '\n' + str(ev.get('text')), 'Нужно разобрать принятое уточнение', state['id']))
            self.work.db.commit()

    @hook('work.note', priority=7)
    def amend_execution(self, ev):
        ctx = self._require_context()
        state = self._work_turns.get(str(ev.get('turn_id')))
        if (not state or state["session"] != ev.get("session")
                or ev.get("scope", state["scope"]) != state["scope"]
                or ev.get("work_id", state["id"]) != state["id"]):
            return
        row = self.work.get(state['id'])
        try:
            decision = self.app.llm.chat_json([
                {'role': 'system', 'content': PLANNER + response_language(ctx.cfg)},
                {'role': 'user', 'content': json.dumps({'request': ev.get('text'), 'current': row['work_request']},
                                                      ensure_ascii=False)}],
                SCHEMA, max_tokens=1800, deadline=time.monotonic() + 120)
        except LLMError:
            decision = None
        if self.ctx is not ctx:
            ev.data['stop'] = True
            return
        if not isinstance(decision, dict):
            self.work.release(state['id'], state['token'], 'blocked', 'Не удалось разобрать уточнение; оно сохранено')
            ev.data['stop'] = True
        elif decision.get('kind') in ('cancel', 'pause'):
            self.work.release(state['id'], state['token'],
                              stop_status(decision['kind'], str(ev.get('text'))), str(ev.get('text')))
            ev.data['stop'] = True
            self._write_plan(state['id'])
        elif decision.get('kind') == 'resume':
            self._route_project(ev, state['id'])
        elif decision.get('kind') == 'chat':
            pass
        elif validate_plan(decision):
            self.work.amend(state['id'], str(ev.get('text')), decision)
            self._route_project(ev, state['id'])
            self._write_plan(state['id'])
        else:
            self.work.release(state['id'], state['token'], 'blocked', 'Не удалось разобрать уточнение; оно сохранено')
            ev.data['stop'] = True
        if isinstance(decision, dict) and (validate_plan(decision) or decision.get('kind') in ('chat', 'resume', 'cancel', 'pause')):
            prefix = "\n" + str(ev.get("text"))
            with self.work.db.transaction("acknowledge one work note"):
                self.work.db.execute(
                    "UPDATE goals SET work_unread=substr(work_unread, length(?)+1) "
                    "WHERE id=? AND substr(work_unread, 1, length(?))=? "
                    "AND (length(work_unread)=length(?) OR substr(work_unread,length(?)+1,1)=char(10))",
                    (prefix, state["id"], prefix, prefix, prefix, prefix),
                )

    @hook('tool.executing', priority=99)
    def execution_pending(self, ev):
        state = self._work_turns.get(str(ev.get('turn_id')))
        if not state or state['session'] != ev.get('session'):
            return
        row = self.work.get(state['id'])
        if row.get('work_token') != state['token']:
            ev.cancel('Работа остановлена владельцем поручения')
            return
        if ev.get('tool') in TOOLS:
            return
        if ev.get('risk') not in ('write', 'danger') and not ev.get('side_effects'):
            return
        pending = row.get('work_pending')
        if pending and state.get('confirmed_action') != pending:
            ev.cancel('Результат прошлого действия неизвестен: ' + pending_tool(pending) + '. Сначала проверь его.')
            return
        if blocked_write(ev, json.loads(row.get('work_quality') or '{}')):
            ev.cancel(HANDOFF)
            return
        state['checked_action'] = ''
        action = json.dumps({'tool': ev.get('tool'), 'args': ev.get('args')}, ensure_ascii=False, default=str)
        self.work.pending(state['id'], state['token'], action)

    @hook('tool.post', priority=94)
    def execution_checkpoint(self, ev):
        state = self._work_turns.get(str(ev.get('turn_id')))
        if not state or state['session'] != ev.get('session'):
            return
        if ev.get('ok') and ev.get('tool') in ('read_file', 'selfdev_read', 'selfdev_diff', 'search_files'):
            state['checked_action'] = self.work.get(state['id']).get('work_pending', '')
        fingerprint = hashlib.sha256(json.dumps([ev.get('tool'), ev.get('args'), ev.get('result')],
                                                ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()
        if ev.get('ok') and fingerprint not in state['seen']:
            state['seen'].add(fingerprint)
            state['activity'] += 1
        pending = self.work.get(state['id']).get('work_pending', '')
        if ev.get('ok') and pending and ev.get('tool') not in TOOLS:
            try:
                if json.loads(pending).get('tool') == ev.get('tool'):
                    receipt = json.dumps(dict(json.loads(pending), result=str(ev.get('result'))[:2000], ok=True), ensure_ascii=False)
                    state['confirmed_action'] = receipt
                    self.work.pending(state['id'], state['token'], receipt)
            except ValueError:
                pass
        self.work.checkpoint(state['id'], state['token'],
                             f"Инструмент: {ev.get('tool')}; уникальных результатов: {state['activity']}")

    @tool("Record what you verified after a pending action. Include evidence before taking another "
          "irreversible step.", risk=Risk.WRITE)
    def goal_action_checked(self, note: str) -> str:
        state = next((s for s in self._work_turns.values() if s['session'] == current_session()
                      and s.get('scope') == current_scope()), None)
        if not state or not note.strip():
            return 'Нужно текущее поручение и описание проверенного результата.'
        pending = self.work.get(state['id']).get('work_pending')
        if not pending or state.get('checked_action') != pending:
            return 'Сначала прочитай фактический результат через read_file/selfdev_read/selfdev_diff/search_files.'
        self.work.pending(state['id'], state['token'], '')
        self.work.checkpoint(state['id'], state['token'], f'Проверено действие {pending_tool(pending)}: {note}')
        state['checked_action'] = ''
        return 'Результат проверен и сохранён. Продолжай оставшиеся пункты без повторения выполненного.'

    def _block_execution(self, ev, state, label):
        reason = pack(profile_locale(self.ctx.cfg))["work"][label]
        if self.work.release(state["id"], state["token"], "blocked", reason):
            self._write_plan(state["id"])
        ev.data["text"] = ev.data["blocked_work_reply"] = reason

    @hook('turn.finishing', priority=95)
    def finish_execution(self, ev):
        state = self._work_turns.get(str(ev.get('turn_id')))
        if not state:
            return
        state['ready'] = False
        if ev.get('demand') or ev.get('retry'):
            return
        row = self.work.get(state['id'])
        if row.get('status') != 'active' or row.get('work_token') != state['token']:
            return
        if row.get('work_pending') and state.get('confirmed_action') != row['work_pending']:
            self._block_execution(ev, state, "pending_result")
            return
        missing = self._completion_gap(row)
        if not missing and str(ev.get('text') or '').strip():
            state['ready'] = True
            return
        review = json.loads(row.get('work_quality') or '{}').get('review') or {}
        if review.get('incomplete_attempts', 0) >= 2:
            self._block_execution(ev, state, "review_incomplete")
            return
        if state['activity'] == state['last_activity']:
            state['idle'] += 1
        else:
            state['idle'] = 0
        state['last_activity'] = state['activity']
        if state['idle'] >= 2:
            self._block_execution(ev, state, "no_progress")
            return
        progress = self.work.progress(state['id'], state['token'], str(ev.get('text') or ''))
        # An empty marker keeps repeated progress in the agent journal only.
        ev.data['work_progress'] = progress
        labels = pack(self.work.locale)["work"]
        ev.data['demand'] = labels['work_active'] + ' ' + (missing or labels['work_final'])

    @hook('turn.end', priority=74)
    def release_execution(self, ev):
        state = self._work_turns.pop(str(ev.get('turn_id')), None)
        if not state:
            return
        turn, row = ev.get('turn'), self.work.get(state['id'])
        status = row.get('status', 'blocked')
        if status in ('active', 'done') and getattr(turn, 'stopped', ''):
            status = 'paused' if 'команд' in turn.stopped else 'blocked'
        if self.work.release(state['id'], state['token'], status, getattr(turn, 'stopped', '') or row.get('note', '')):
            self._write_plan(state['id'])

    @hook('work.completed', priority=95)
    def complete_execution(self, ev):
        state = self._work_turns.get(str(ev.get('turn_id')))
        if not state or not state.get('ready'):
            return
        row = self.work.get(state['id'])
        if row.get('status') != 'active' or row.get('work_token') != state['token'] or self._completion_gap(row):
            return
        with self.work.db.transaction('приёмка итогового ответа'):
            self.work.db.execute(
                "UPDATE goals SET status='done',note='' WHERE id=? AND work_token=? AND status='active' "
                "AND work_unread='' AND work_pending='' AND work_quality=? "
                "AND NOT EXISTS (SELECT 1 FROM goal_steps WHERE goal_id=goals.id AND status!='done')",
                (state['id'], state['token'], row['work_quality']))

    @hook('turn.closed', priority=95)
    def close_execution(self, ev):
        state = self._work_turns.pop(str(ev.get('turn_id')), None)
        if state:
            self.work.release(state['id'], state['token'], 'blocked', 'исполнение оборвалось; проверь checkpoint перед повтором')
