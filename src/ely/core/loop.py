"""Agent turn loop."""

from __future__ import annotations

import hashlib
import itertools
import json
import logging
import re
import shlex
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from ..i18n import pack, profile_locale
from ..kernel.bus import Bus
from ..kernel.contracts import Risk, ToolSpec, salvage_args, validate_tool_args
from ..kernel.journal import Journal
from ..kernel.turnctx import get_turn_id, new_turn_id, reset_turn_id, set_turn_id
from . import language, russian as russian_text
from .autonomy import filter_session_tools, will_tool_allowed
from .causality import add_causal_episode, appraisal_for
from .context import ContextManager
from .dialogue import checked_recap, ordinary_chat, prepare_dialogue, spoken_text
from .http import HTTPError
from .initiative import initiative_turn
from .journal_edit import pending, reconcile
from .llm import LLMError, Reply
from .panel_history import record_turn
from .panel_session import journal_name, restore_panel
from .safety import (
    GUEST_TOOLS,
    MODERATOR_OPERATIONS,
    MODERATOR_TOOLS,
    Level,
    Role,
    Safety,
)
from .scope import (
    reset_role,
    reset_scope,
    reset_session,
    set_role,
    set_scope,
    set_session,
)
from .temporal import interval_only
from .workstate import WorkState

log = logging.getLogger("ely.loop")

TOOL_RETRIES = 2
BARREN_TOOL_LIMIT = 4

from .toolstep import (  # noqa: F401 - Preserve the previous public import
    REPEAT_LIMIT,
    SAME_CALL_LIMIT,
    run_calls,
)

TURN_START_HOOKS = 600.0
TOOL_PRE_HOOKS = 10.0


TURN_END_HOOKS = 10.0
FINAL_ANSWER_RESERVE = 90.0

SYNC_BUS_EVENTS = frozenset({"turn.opening", "model.used", "turn.start", "turn.finishing", "turn.end", "tool.pre", "tool.executing", "tool.blocked", "tool.post", "tools.activate", "tools.deactivate", "work.note", "work.received", "work.completed"})
NOTIFY_BUS_EVENTS = frozenset({"context.pressure", "model.reply", "model.context", "model.timeout", "model.down", "model.thought_leak", "hook.failed"})


INLINE_RESULT_TOOLS = frozenset({"skill_load"})
CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
CYRILLIC_RE = re.compile(r"[А-Яа-яЁё]")

@dataclass
class Turn:

    text: str = ""
    tool_calls: int = 0
    steps: int = 0
    elapsed: float = 0.0
    stopped: str = ""
    compactions: int = 0
    notes: list[str] = field(default_factory=list)
    turn_id: str = ""


_FACT_WRITES = frozenset({"remember", "memory_update"})


DOWN_MARK = "[модель была недоступна — ответа не было]"
STOP_MARK = "[ход прерван командой, ответа не было]"


STREAM_EVERY = 2.5


def join_prefill(prefill: str, content: str) -> str:

    if content.startswith(prefill):
        return content
    if not content or prefill[-1:].isspace() \
            or content[:1] in (" ", "\n", ",", ".", "!", "?", "…"):
        return prefill + content
    return f"{prefill} {content}"


class AgentBusy(RuntimeError):
    """Turn admission failed before executing any work."""


class Agent:
    russian = True

    def __init__(self, *, cfg, llm, store, registry, bus: Bus,
                 prompt_builder: Callable[..., str | tuple[str, str]],
                 tool_prompt: Callable[[set[str]], str] | None = None,
                 approve: Callable[[str, str], bool] | None = None,
                 on_event: Callable[[str, dict], None] | None = None,
                 should_stop: Callable[[], bool] | None = None,
                 session_id: str | None = None, scope: str = "default",
                 role: str = "admin", shared_history: tuple[str, str] | None = None):
        self.cfg = cfg
        self.locale = profile_locale(cfg)
        self.strings = pack(self.locale)
        self.russian = self.locale == "ru"
        self.llm = llm
        self.store = store
        self.registry = registry
        self.bus = bus


        self._prefill = ""
        self._retry_note = ""
        self.safety = Safety(cfg.safety)
        self.ctxman = ContextManager(llm, cfg)
        self.build_prompt = prompt_builder
        self.tool_prompt = tool_prompt


        self._tail = ""
        self._words_last = False
        self.approve = approve or (lambda action, reason: False)
        self.notify = on_event or (lambda kind, data: None)


        self.should_stop = should_stop or (lambda: False)

        self.abort = threading.Event()
        self.tool_allowlist: set[str] | None = None


        self.stream_text = False

        self.scope = scope
        self.role = Role(role) if role in ("admin", "moderator", "guest") else Role.GUEST
        self.session_id = session_id or f"s{int(time.time())}-{uuid.uuid4().hex[:6]}"


        self._active_lock = threading.Lock()

        self.active = filter_session_tools(
            self.session_id, {t.name for t in registry.core_tools()})
        if self.role is Role.GUEST:


            self.active &= GUEST_TOOLS
        elif self.role is Role.MODERATOR:
            self.active &= MODERATOR_TOOLS
        self._subscription_owner = f"agent:{self.session_id}:{uuid.uuid4().hex}"
        bus.on("work.interrupt", self._interrupt_work, owner=self._subscription_owner)
        bus.on("tools.activate", self._activate, owner=self._subscription_owner)
        bus.on("tools.deactivate", self._deactivate,
               owner=self._subscription_owner)

        self.history_id = shared_history[0] if shared_history else self.session_id
        self.history_scope = shared_history[1] if shared_history else scope
        self.journal = Journal(cfg.paths.home, journal_name(self.history_id, self.history_scope))
        self.messages: list[dict] = []
        self.work = WorkState(locale=self.locale)
        self._seen_mark = 0
        self._recent: list[str] = []


        self._repeat_count: dict[str, int] = {}
        self._same_result: dict[str, tuple[int, str]] = {}
        self._tool_results: dict[str, list[str]] = {}
        self._notes: list[str] = []
        self._notes_lock = threading.Lock()
        self._busy_lock = threading.Lock()


        self.last_active = time.time()
        self.busy = False
        self.store.open_session(self.session_id, source="core", scope=scope)
        if shared_history:
            self.store.open_session(self.history_id, source="core", scope=shared_history[1])
        self._turn_deadline = 0.0
        self._turn_input = ""


    def ask(self, text: str, *, preset: str | None = None,
            reference: str = "", images: list[dict] | None = None) -> Turn:


        caption = text if images else None
        if images and not self.cfg.model.vision:
            text += "\n\n[" + self.strings["prompt"]["vision_unavailable"] + "]"
            images = None
        with self._busy_lock:
            if self.busy:
                raise AgentBusy(
                    "в этой сессии уже идёт ход — дождись ответа или /stop")
            self.busy = True


        self._reference = reference
        self._photo_caption = caption
        self.abort.clear()
        self._accepting_notes = True
        try:
            if self._journal_pending():
                self.resume_from_journal()
            with initiative_turn(self, text):
                return self._ask_owned(text, preset=preset, images=images)
        finally:
            self._reference = ""
            self._photo_caption = None
            if images:
                for message in self.messages:
                    if message.get("role") == "user" and isinstance(message.get("content"), list):
                        text_only, had_images = self._content_text(message["content"])
                        if had_images:
                            message["content"] = text_only
            self.last_active = time.time()
            with self._busy_lock:
                self.busy = False
            self._accepting_notes = False

    def _ask_owned(self, text: str, *, preset: str | None = None,
                   images: list[dict] | None = None) -> Turn:
        started = time.time()
        self.work = WorkState(goal=text, locale=self.locale)
        self._work_id = 0
        self._turn_deadline = time.monotonic() + self.cfg.agent.turn_timeout
        self._recent = []
        self._same_result = {}
        self._tool_results = {}
        self._claim_checked = False
        turn = Turn(turn_id=new_turn_id())
        tid_token = set_turn_id(turn.turn_id)
        try:
            result = self._ask_body(turn, started, text, preset=preset,
                                    images=images)
            add_causal_episode(self.store.db, self.work, turn, self.scope, self.session_id,
                               appraisal=appraisal_for(self))
            if self.work.has_work_evidence() and not result.text.endswith("ответа не было]"):
                report = self.work.factual_report()
                if result.text.strip() and not result.stopped and self.work.review_only_success():
                    result.notes.append(report)
                else:
                    result.text = f"{result.text}\n\n---\n{report}"
            return result
        finally:
            try:
                self._emit("turn.closed", session=self.session_id,
                           scope=self.scope, turn_id=turn.turn_id)
            finally:
                reset_turn_id(tid_token)

    def _emit(self, name: str, **data):

        tid = get_turn_id()
        if tid and "turn_id" not in data:
            data["turn_id"] = tid
        if name in SYNC_BUS_EVENTS:
            return self.bus.emit_sync(name, **data)
        if name in NOTIFY_BUS_EVENTS:
            return self.bus.notify(name, **data)
        return self.bus.emit(name, **data)

    def _ask_body(self, turn: Turn, started: float, text: str, *,
                  preset: str | None = None,
                  images: list[dict] | None = None) -> Turn:


        self._emit('turn.opening', session=self.session_id, scope=self.scope, role=self.role.value,
                   turn_id=turn.turn_id)
        self._ensure_system(said=text)
        self._words_last = self.russian and ordinary_chat(self, text)
        note, selection = prepare_dialogue(self, text, started)
        self._focused_input = text if selection and not images else ""
        self._source_check = (selection if self._focused_input and selection
                              and (selection.unknown_author or selection.recap or selection.exclusion
                                   or selection.discussion or selection.roles or selection.requester) else None)
        if note:
            self._tail += f"\n\n{note}"
        provisional: str | list[dict]
        reference = getattr(self, "_reference", "")
        if reference and self.cfg.safety.redact_secrets:
            self._reference = reference = Safety.redact(reference)
        provisional = [{"type": "text", "text": text}, *images] if images else text
        offered = sorted(self._dialogue_tools())
        frames = self._with_tools(self.messages, self.registry.schemas(offered))
        input_tokens = self.llm.count_messages(
            self._with_tail([*frames, {"role": "user", "content": provisional}]))


        from .work import input_metadata
        original = self._photo_caption if self._photo_caption is not None else text
        metadata = input_metadata()
        ev = self._emit("turn.start", session=self.session_id, **metadata,
                        history_id=self.history_id, history_scope=self.history_scope,
                        text=text, scope=self.scope, role=self.role.value,
                        input_tokens=input_tokens, tools=offered,
                        turn_id=turn.turn_id,
                        hook_timeout=TURN_START_HOOKS)
        if ev.cancelled:


            turn.stopped = ev.reason
            turn.text = ev.data.get("reply", "")
            return turn
        text = ev.data.get("text", text)
        self._work_id = ev.data.get("work_id", 0)
        preset = ev.data.get("preset", preset)
        self._turn_input = text
        keep = ev.data.get("keep_turns")
        if isinstance(keep, int) and keep >= 1:
            self._keep_turns(keep)

        if images:
            content: str | list[dict] = [
                {"type": "text", "text": text or "Что на изображении?"},
                *images,
            ]
        else:
            content = text
        self._drop_failed_retry(text)
        self._append({"role": "user", "content": content, "t": started},
                     user_input=original, journal_only=bool(metadata["recover_work_id"]))


        scope_token = set_scope(self.scope)
        role_token = set_role(self.role.value)
        session_token = set_session(self.session_id)
        try:
            return self._loop(turn, preset, started)
        finally:
            self._source_check = None
            reset_session(session_token)
            reset_role(role_token)
            reset_scope(scope_token)

    def _loop(self, turn: Turn, preset, started: float) -> Turn:
        from . import work
        for step in (itertools.count() if work.active(self) else range(self.cfg.agent.max_turns)):
            if time.monotonic() >= self._turn_deadline:
                if work.active(self):
                    self._turn_deadline = time.monotonic() + self.cfg.agent.turn_timeout
                else:
                    turn.stopped = "исчерпан общий бюджет времени хода"
                    break
            if self.should_stop() or self.abort.is_set():
                turn.stopped = "остановлено по твоей команде"
                turn.text = turn.text or self.strings["ui"]["stopped"]
                self._append({"role": "assistant", "content": turn.text})
                break

            tools = self.registry.schemas(sorted(self._dialogue_tools()))
            turn.steps = step + 1
            self._drain_notes()
            if self.abort.is_set():
                continue

            if self.ctxman.needs_compaction(self._with_tools(self.messages, tools)):
                candidate = self.work.before_compaction(self.messages)
                compacted, note = self.ctxman.compact(candidate)
                turn.notes.append(note)
                if compacted is not candidate:
                    self.messages = compacted
                    turn.compactions += 1
                    self.notify("compacted", {"note": note})
                    self._emit("context.pressure", session=self.session_id,
                               scope=self.scope, compactions=turn.compactions, turn=turn)

            try:
                reply = self._call_model(tools, preset)
            except LLMError as e:
                if self._image_rejected(e) and self._replace_failed_images():
                    if time.monotonic() >= self._turn_deadline:


                        log.warning("сервер отверг изображение, но бюджет хода "
                                    "исчерпан — повтор не начинаю")
                        turn.notes.append("изображение отвергнуто; на повтор "
                                          "не осталось времени")
                    else:
                        log.warning("сервер отверг мультимодальный запрос: %s; "
                                    "повторяю с guard", e)
                        turn.notes.append("сервер отверг изображение; включён guard")
                        try:
                            reply = self._call_model(tools, preset)
                        except LLMError as fallback_error:
                            e = fallback_error
                        else:

                            e = None  # type: ignore[assignment]
                if e is not None:
                    turn.stopped = str(e)
                    if self._is_timeout(e):


                        turn.text = self.strings["ui"]["timeout"]
                        self._append({"role": "assistant", "content": turn.text})
                        self._emit("model.timeout", error=str(e))
                        self.notify("model_timeout", {"error": str(e)})
                    elif self.abort.is_set():


                        turn.stopped = "прервано командой"
                        self._append({"role": "assistant", "content": STOP_MARK})
                    else:


                        self._append({"role": "assistant", "content": DOWN_MARK})
                        self._emit("model.down", error=str(e))
                        self.notify("model_down", {"error": str(e)})
                    break

            if work.active(self) and self._drain_notes():
                continue
            if self.should_stop() or self.abort.is_set():
                turn.stopped = 'остановлено по твоей команде'
                turn.text = self.strings["ui"]["stopped"]
                self._append({'role': 'assistant', 'content': turn.text})
                break

            if not reply.wants_tools:
                if reply.finish == "length" and reply.content:
                    reply = self._continue_truncated_prose(reply, preset)
                    if reply.finish == "length":
                        turn.stopped = (
                            "ответ всё ещё упирается в лимит после трёх продолжений")


                    from ely.core.store import is_game_session

                    from . import thought_leak
                    reply.content, _cut = thought_leak.strip(
                        str(reply.content or ""),
                        strict=is_game_session(str(self.session_id or "")),
                        russian=self.russian)
                if self.russian and self._mixed_cjk(reply.content):
                    reply = self._regenerate_russian(reply.content)
                elif self.russian and self._english_answer(reply.content):
                    reply = self._regenerate_russian(reply.content,
                                                     english=True) or reply
                turn.text = self._clean_service_blocks(reply.content.strip())
                if not turn.text and (preset != "game" or reply.finish == "error"):
                    turn.text = self.strings["ui"]["error"]
                if (self._words_last and reply.finish == "stop" and not self._reference
                        and (turn.steps == 1 or self._source_check)
                        and isinstance(self.messages[-1].get("content"), str)):
                    turn.text = checked_recap(self, self._turn_input, turn.text, self._source_check)
                cleaned, echoed = self._strip_echo(turn.text)
                if echoed:
                    turn.notes.append("эхо входа убрано из ответа")
                    log.warning("модель ответила эхом входа — вырезаю")
                    turn.text = cleaned


                    if (not cleaned.strip()
                            and turn.notes.count("эхо входа убрано из ответа") == 1
                            and time.monotonic() < self._turn_deadline):
                        self._append({"role": "assistant",
                                      "content": reply.content or "(пусто)"})
                        self._append({"role": "user", "content":
                                      self.strings["prompt"]["retry"]})
                        turn.text = ""
                        continue
                if self.russian:
                    turn.text = self._fix_stray_english(turn.text, turn)
                if reply.truncated_thinking:
                    notice = {"length": "retry", "timeout": "timeout", "": "interrupted"}
                    turn.text = self.strings["ui"][notice.get(reply.finish, "error")]
                    turn.stopped = "оборвано на размышлениях"
                    log.warning("пустой content при %d символах размышлений, finish=%s",
                                len(reply.reasoning), reply.finish)
                elif work.active(self) or time.monotonic() < self._turn_deadline:


                    ev = self._emit("turn.finishing", session=self.session_id,
                                       scope=self.scope, text=turn.text,
                                       hook_timeout=20.0)
                    if self._drain_notes() or self.should_stop() or self.abort.is_set():
                        continue
                    demand = str(ev.data.get("demand") or "") if ev else ""
                    retry = (ev.data.get("retry") or {}) if ev else {}
                    verified = ev.data.get("verified") if ev else None
                    if isinstance(verified, list):
                        self.work.observe_verification([str(path) for path in verified])


                    polished = ev.data.get("text") if ev else None
                    if isinstance(polished, str) and polished.strip() \
                            and not retry and not demand:
                        turn.text = polished
                    if retry:


                        self._retry_note = str(retry.get("note") or "")
                        self._prefill = str(retry.get("prefill") or "")
                        turn.notes.append(str(retry.get("why") or
                                              "ответ переспрошен"))
                        turn.text = ""
                        continue
                    # A saved stop notice is already authoritative. Asking the model again
                    # can replace it with an unverified completion after the lease is gone.
                    blocked = ev.get("blocked_work_reply") if ev and work.active(self) else None
                    if not demand and not self._claim_checked and not (blocked and blocked == turn.text):


                        demand = self._honesty_demand(turn)
                        if demand:
                            self._claim_checked = True
                            turn.notes.append("проверка честности и точности — "
                                              "возвращено")
                            log.info("ответ возвращён на доработку после проверки")
                    if demand:
                        self._append({"role": "assistant", "content": turn.text,
                                      "_work_progress": ev.get('work_progress') if ev else None})
                        work.progress(self, ev)
                        self._append({"role": "user", "content":
                                      "[Служебно, не от человека] " + demand})
                        turn.notes.append("ответ возвращён на доработку")
                        turn.text = ""
                        continue
                if not work.finalize(self):
                    continue
                self._append({"role": "assistant", "content": turn.text})
                break

            self._append({
                "role": "assistant",
                "content": language.mend_step(reply.content or "", self._turn_input or "") if self.russian else (reply.content or ""),
                "tool_calls": [{
                    "id": tc.id, "type": "function",
                    "function": {"name": tc.name,
                                 "arguments": json.dumps(tc.args, ensure_ascii=False)},
                } for tc in reply.tool_calls],
            })


            nudge = self.russian and self._english_answer(reply.content or "")
            if nudge:
                turn.notes.append("реплика по-английски — попросила писать по-русски")


            if self.should_stop() or self.abort.is_set():
                for tc in reply.tool_calls:
                    self._append({"role": "tool", "tool_call_id": tc.id,
                                  "name": tc.name,
                                  "content": "ОТМЕНЕНО: остановлено по команде"})
                turn.stopped = "остановлено по твоей команде"
                turn.text = turn.text or self.strings["ui"]["stopped"]
                self._append({"role": "assistant", "content": turn.text})
                break

            run_calls(self, reply, turn, nudge)
            if turn.stopped:
                break
        else:
            turn.stopped = f"достигнут потолок в {self.cfg.agent.max_turns} шагов"

        turn.elapsed = time.time() - started


        self._emit("turn.end", session=self.session_id, turn=turn,
                   scope=self.scope, turn_id=turn.turn_id,
                   hook_timeout=TURN_END_HOOKS)
        return turn


    def _keep_turns(self, keep: int) -> None:

        start = 1 if self.messages and \
            self.messages[0].get("role") == "system" else 0
        users = [i for i in range(start, len(self.messages))
                 if self.messages[i].get("role") == "user"]
        if len(users) <= keep:
            return
        border = users[-keep] if keep else len(self.messages)
        dropped = border - start
        self.messages = [*self.messages[:start], *self.messages[border:]]
        log.info("история: убрано %d сообщений до последних %d реплик "
                 "(пересказано в другом месте)", dropped, keep)

    def _honesty_demand(self, turn: Turn) -> str:
        from .honesty import turn_demand
        return turn_demand(self, turn)

    def _drop_failed_retry(self, text: str) -> None:


        tail = 0
        while tail < len(self.messages):
            msg = self.messages[-1 - tail]
            content = msg.get("content")
            if msg.get("role") == "assistant" and isinstance(content, str) \
                    and content.startswith("[") and content.endswith("ответа не было]"):
                tail += 1
                continue
            break
        if not tail or tail >= len(self.messages):
            return
        before = self.messages[-1 - tail]
        if before.get("role") != "user" or not isinstance(before.get("content"), str):
            return

        def core(value: str) -> str:
            return " ".join(str(value).split("\n\n[", 1)[0].split()).lower()

        if core(before["content"]) == core(text):
            del self.messages[-1 - tail:]

    def add_note(self, text: str) -> bool:

        if not text.strip():
            return False
        with self._notes_lock:
            if not getattr(self, '_accepting_notes', True):
                return False
            self._notes.append(text.strip())
            if getattr(self, '_work_id', 0):
                self._emit('work.received', session=self.session_id, scope=self.scope, text=text.strip(),
                           work_id=self._work_id)
        return True

    def _drain_notes(self) -> bool:
        with self._notes_lock:
            notes, self._notes = self._notes, []
        for note in notes:
            log.info("уточнение на ходу: %s", note[:80])
            self._append({"role": "user",
                          "content": f"[уточнение по ходу дела] {note}"}, user_input=note)
            if getattr(self, '_work_id', 0):
                ev = self._emit('work.note', session=self.session_id, scope=self.scope,
                                text=note, hook_timeout=120.)
                if ev.get('stop'):
                    self.abort.set()
        return bool(notes)

    def _interrupt_work(self, ev) -> None:
        if self.busy and self._for_me(ev) and ev.get("work_id") == getattr(self, "_work_id", 0):
            self.abort.set()

    def _for_me(self, ev) -> bool:

        target = str(ev.get("session") or "")
        if target:
            return target == self.session_id and (not ev.get("scope") or ev.get("scope") == self.scope)


        area = str(ev.get("scope") or "")
        return not area or area == self.scope

    def _activate(self, ev) -> None:
        if not self._for_me(ev):
            return
        added = filter_session_tools(
            self.session_id, set(ev.get("names", [])) & set(self.registry.tools))
        if self.role is Role.GUEST:
            added &= GUEST_TOOLS
        elif self.role is Role.MODERATOR:
            added &= MODERATOR_TOOLS
        if (allowed := getattr(self, "tool_allowlist", None)) is not None:
            added &= allowed
        with self._active_lock:
            fresh = added - self.active
            if fresh:
                log.info("подключены инструменты: %s", ", ".join(sorted(fresh)))
            self.active |= added

    def _deactivate(self, ev) -> None:

        if not self._for_me(ev):
            return
        core = {t.name for t in self.registry.core_tools()}
        keep = {"tool_search"} if ev.get("core") else core
        gone = (set(ev.get("names", [])) & set(self.registry.tools)) - keep
        with self._active_lock:
            dropped = gone & self.active
            if dropped:
                log.info("сняты инструменты: %s", ", ".join(sorted(dropped)))
            self.active -= gone

    def _offered(self) -> set[str]:
        with self._active_lock:
            return set(self.active) if self.tool_allowlist is None else self.active & self.tool_allowlist

    def _dialogue_tools(self) -> set[str]:
        offered = self._offered()
        check = getattr(self, "_source_check", None)
        return offered - _FACT_WRITES if check and check.discussion else offered

    def _with_tools(self, messages, tools):
        """Render from the exact schemas for this call, keeping stored history stable."""
        if not self.tool_prompt or not messages or messages[0].get("role") != "system":
            return messages
        names = {spec["function"]["name"] for spec in tools or ()}
        system = messages[0]
        content = system["content"] + "\n\n" + self.tool_prompt(names)
        return [{**system, "content": content}, *messages[1:]]

    def _prompt_parts(self, names=None, **kwargs):
        if getattr(self, "tool_prompt", None):
            if names is None:
                names = self._offered()
            return self.build_prompt(runtime_tools=names, **kwargs)
        try:
            return self.build_prompt(**kwargs)
        except TypeError as error:
            if not any(key in str(error) for key in kwargs):
                raise
            return self.build_prompt()

    def _ensure_system(self, said: str | None = None) -> None:
        built = self._prompt_parts(**({"said": said} if said is not None else {}))
        if isinstance(built, tuple):
            system, self._tail = built
        else:
            system, self._tail = built, ""
        if self.russian and said and not self.session_id.startswith(("will-", "cron-", "briefing-")):
            from .store import is_game_session
            hint = russian_text.guide(said, self.messages, game=is_game_session(self.session_id))
            if hint:
                self._tail = f"{self._tail}\n\n{hint}" if self._tail else hint
        if self.messages and self.messages[0].get("role") == "system":
            self.messages[0]["content"] = system
        else:
            self.messages.insert(0, {"role": "system", "content": system})

    def warm(self) -> dict:

        if getattr(self, "busy", False):
            return {"skipped": "идёт ход"}
        names = self._offered()
        built = self._prompt_parts(names, warm=True)
        system = built[0] if isinstance(built, tuple) else built
        history = [m for m in self.messages if m.get("role") != "system"]
        if not history:
            return {"skipped": "истории нет — греть нечего"}
        tools = self.registry.schemas(sorted(names))


        if len(history) >= 2 and history[-1].get("role") == "assistant" \
                and history[-2].get("role") == "assistant":
            history = [*history, {"role": "user", "content": "."}]
        started = time.monotonic()
        frames = self._with_tools([{"role": "system", "content": system}, *history], tools)
        reply = self.llm.chat(frames, tools=tools or None, max_tokens=1)
        timings = dict(getattr(reply, "timings", None) or {})
        return {"messages": len(history), "prompt_n": timings.get("prompt_n"),
                "cache_n": timings.get("cache_n"),
                "seconds": round(time.monotonic() - started, 1)}

    def _append(self, msg: dict, *, user_input: str | None = None, journal_only: bool = False) -> None:
        progress_marker = msg.pop('_work_progress', None)
        content = msg.get("content")
        if self.cfg.safety.redact_secrets:
            if isinstance(content, str):
                msg["content"] = Safety.redact(content)
            elif isinstance(content, list):
                for part in content:
                    if isinstance(part, dict) and part.get("type") == "text":
                        part["text"] = Safety.redact(str(part.get("text") or ""))
        self.messages.append(msg)


        # The agent needs retry instructions, but they are not user messages.
        if msg["role"] == "user" and user_input is None:
            journal_only = True
        record_turn(self.store, self.journal, self.history_id, self.history_scope, msg,
                    self._content_text, progress_marker, user_input,
                    Safety.redact if self.cfg.safety.redact_secrets else None,
                    journal_only=journal_only)

    @staticmethod
    def _content_text(content) -> tuple[str, bool]:
        if not isinstance(content, list):
            return str(content or ""), False
        text = "\n".join(
            str(part.get("text") or "")
            for part in content if isinstance(part, dict)
            and part.get("type") == "text")
        images = any(isinstance(part, dict) and part.get("type") == "image_url"
                     for part in content)
        return text, images

    def _with_tail(self, messages: list[dict]) -> list[dict]:

        tail = getattr(self, "_tail", "")
        reference = getattr(self, "_reference", "")
        if reference:
            tail = f"{reference}\n\n{tail}" if tail else reference
        note = getattr(self, "_retry_note", "")
        if note:
            tail = f"{tail}\n\n{note}" if tail else note
        if not tail:
            return messages
        for i in range(len(messages) - 1, -1, -1):
            msg = messages[i]
            if msg.get("role") != "user":
                continue
            content = msg.get("content")
            prefix = messages[:i]
            if (getattr(self, "_words_last", False) and not reference and not note
                    and isinstance(content, str) and content):
                following = messages[i + 1:]
                focused = content == getattr(self, "_focused_input", "")
                only_recall = all(
                    (m.get("role") == "tool" and m.get("name") == "recall")
                    or (m.get("role") == "assistant" and m.get("tool_calls")
                        and all(c.get("function", {}).get("name") == "recall" for c in m["tool_calls"]))
                    for m in following)
                if ((focused and only_recall)
                        or (not following and "[Временной разрыв." in tail and interval_only(content))):
                    prefix = [m for m in prefix if m.get("role") in ("system", "developer")]
            if getattr(self, "_words_last", False):
                context = tail + "\n\n[Слова человека]\n"
                if isinstance(content, list):
                    content = [{"type": "text", "text": context}, *content]
                else:
                    content = context + spoken_text(content or "")
            elif isinstance(content, list):
                content = [*content, {"type": "text", "text": "\n\n" + tail}]
            else:
                content = f"{content or ''}\n\n{tail}"
            return [*prefix, {**msg, "content": content}, *messages[i + 1:]]
        return messages

    def _prefix_report(self, sent: list[dict], tools) -> dict:

        def dump(x) -> str:
            return json.dumps(x, ensure_ascii=False, sort_keys=True)

        tools_now = hashlib.sha1(dump(tools or []).encode()).hexdigest()[:10]
        msgs = [hashlib.sha1(dump(m).encode()).hexdigest()[:10] for m in sent]
        before = getattr(self, "_last_prefix", None)
        self._last_prefix = (tools_now, msgs)
        if not before:
            return {"first": True}
        tools_then, msgs_then = before
        same = 0
        for a, b in zip(msgs_then, msgs, strict=False):
            if a != b:
                break
            same += 1
        return {"tools_same": tools_then == tools_now,
                "same_msgs": same, "prev_msgs": len(msgs_then)}

    def _call_model(self, tools, preset):
        started = time.monotonic()
        sent = self._with_tools(self._with_tail(self.messages), tools)


        prefill = getattr(self, "_prefill", "")
        self._prefill = ""
        self._retry_note = ""
        if prefill:
            sent = [*sent, {"role": "assistant", "content": prefill}]
        prefix = self._prefix_report(sent, tools)
        on_delta = None
        if self.stream_text:
            from .thought_leak import chat_preview, game_preview

            shown = {"at": 0.0, "text": ""}

            def on_delta(text: str) -> None:


                now = time.monotonic()
                if now - shown["at"] < STREAM_EVERY:
                    return
                text = (game_preview(text, russian=self.russian)
                        if preset == "game" else chat_preview(text))
                if self.russian:
                    text = russian_text.mend_prose(text, self._turn_input, game=preset == "game")
                if text == shown["text"]:
                    return
                shown.update(at=now, text=text)
                self.notify("text_delta", {"text": text})

        self._turn_tools = list(tools or [])
        call_deadline = self._turn_deadline
        preset_body = getattr(self.llm, "preset_body", None)
        thinking = bool(preset_body(
            preset or getattr(self.llm, "preset", None)).get("thinking")) \
            if callable(preset_body) else False
        if thinking and call_deadline:


            call_deadline = min(call_deadline, max(time.monotonic() + 5.0,
                                                   call_deadline - FINAL_ANSWER_RESERVE))
        reply = self.llm.chat(sent, tools=tools,
                              preset=preset, deadline=call_deadline,
                              abort=self.abort, on_delta=on_delta)


        self._emit('model.used', session=self.session_id, scope=self.scope)


        self._emit("model.reply", session=self.session_id,
                      scope=self.scope,
                      timings=dict(getattr(reply, "timings", None) or {}),
                      usage=dict(getattr(reply, "usage", None) or {}),
                      finish=str(getattr(reply, "finish", "") or ""),
                      wall=round(time.monotonic() - started, 2),
                      reasoning=len(getattr(reply, "reasoning", "") or ""),
                      prefix=prefix)


        self._emit("model.context", session=self.session_id,
                      scope=self.scope, messages=sent, tools=tools,
                      reply=str(getattr(reply, "content", "") or ""))
        if getattr(reply, "reasoning", "") and preset == "game" \
                and not self.llm.preset_body("game").get("thinking"):
            log.warning("ведущая думала %d знаков при выключенных размышлениях",
                        len(reply.reasoning))
        if prefill:
            reply.content = join_prefill(prefill, str(reply.content or ""))
        return self._without_thoughts(reply, sent, tools, preset)

    def _aux_tools(self) -> dict:

        tools = getattr(self, "_turn_tools", None) or []
        return {"tools": tools, "tool_choice": "none"} if tools else {"tools": []}


    THOUGHT_RETRY_BELOW = 200

    def _without_thoughts(self, reply, sent, tools, preset):

        from ely.core.store import is_game_session

        from . import thought_leak


        strict = is_game_session(str(self.session_id or ""))
        plan = ""
        if not strict and reply.content:


            kept, plan = thought_leak.planning(str(reply.content))
            if plan:
                log.warning("разбор реплики в ответе (%d знаков) — вырезан: %s",
                            len(plan), plan[:200].replace("\n", " ⏎ "))
                self._emit("model.thought_leak", session=self.session_id,
                           scope=self.scope, chars=len(plan), sample=plan[:400])
                reply.content = kept
        if getattr(reply, "tool_calls", None):
            return reply
        content = str(reply.content or "")
        cleaned, cut = thought_leak.strip(content, strict=strict, russian=self.russian)
        if cut:
            log.warning("размышления в ответе (%d знаков) — вырезаны: %s",
                        len(cut), cut[:200].replace("\n", " ⏎ "))
            self._emit("model.thought_leak", session=self.session_id,
                       scope=self.scope, chars=len(cut), sample=cut[:400])
            reply.content = cleaned
        empty = bool(plan and not cleaned.strip()) or getattr(reply, "truncated_thinking", False) or (
            strict and cut and (not cleaned.strip() or (
                self.russian and thought_leak.prose_left(cleaned) < self.THOUGHT_RETRY_BELOW)))
        if not empty or self.abort.is_set() or self.should_stop():
            return reply
        if time.monotonic() >= self._turn_deadline:
            if not cleaned.strip():
                raise LLMError("Model request deadline exceeded")
            return reply
        log.warning("после размышлений ответа нет (%d знаков мысли, %d прозы) "
                    "— переспрашиваю без размышлений",
                    len(getattr(reply, "reasoning", "") or "") + len(cut),
                    len(cleaned))
        try:
            again = self.llm.chat(sent, tools=tools, preset=preset,
                                  deadline=self._turn_deadline,
                                  abort=self.abort, thinking=False,
                                  max_tokens=512, tool_choice="none")
        except LLMError as error:
            log.warning("переспрос без размышлений не удался: %s", error)
            if cleaned.strip() or self.abort.is_set():
                return reply
            if self._is_timeout(error):
                raise
            return Reply(finish="error")
        if getattr(again, "tool_calls", None):
            return Reply(finish="error")
        again.content, more = thought_leak.strip(
            str(again.content or ""), strict=strict, russian=self.russian)
        if not strict:
            again.content, more_plan = thought_leak.planning(again.content)
            more = more or more_plan
        if more:
            log.warning("и без размышлений модель написала черновик — вырезан")
        return again

    def force_stop(self) -> None:

        self.abort.set()


        import traceback
        caller = " ← ".join(f"{Path(f.filename).parent.name}/{Path(f.filename).name}:"
                            f"{f.lineno} {f.name}"
                            for f in traceback.extract_stack()[-4:-1][::-1])
        log.warning("ход оборван force_stop (%s, занят=%s): %s",
                    getattr(self, "session_id", "?"), getattr(self, "busy", "?"),
                    caller)


    def _continue_truncated_prose(self, reply, preset):

        combined = reply.content
        current = reply
        for _ in range(3):
            if current.finish != "length" or time.monotonic() >= self._turn_deadline:
                break
            continuation_messages = self._with_tail(self.messages) + [
                {"role": "assistant", "content": combined},
                {"role": "user", "content":
                 "[Служебно: The previous reply hit the length limit. Continue from the very "
                 "next character in the same language. Output only the continuation, "
                 "without repeating text or adding an introduction.]"},
            ]
            try:


                current = self.llm.chat(
                    continuation_messages, **self._aux_tools(), preset=preset,
                    deadline=self._turn_deadline, thinking=False)
            except LLMError as error:
                log.warning("продолжение оборванного ответа не удалось: %s", error)
                break
            combined += current.content
        current.content = combined
        return current

    @staticmethod
    def _error_chain(error: BaseException):
        seen: set[int] = set()
        current: BaseException | None = error
        while current is not None and id(current) not in seen:
            seen.add(id(current))
            yield current
            current = current.__cause__ or current.__context__

    @classmethod
    def _image_rejected(cls, error: BaseException) -> bool:

        markers = ("image", "vision", "multimodal", "mmproj", "image_url",
                   "картин", "изображ")
        deny = ("отверг", "reject", "unsupported", "not supported",
                "не поддерж", "недоступ")
        for cause in cls._error_chain(error):
            text = str(cause).lower()
            if any(marker in text for marker in markers) and any(
                    word in text for word in deny):
                return True
            if isinstance(cause, HTTPError) and cause.status in {
                    400, 413, 415, 422, 500}:
                body = (cause.body or "").lower()
                if any(marker in body for marker in markers):
                    return True
        return False

    @classmethod
    def _is_timeout(cls, error: BaseException) -> bool:
        for cause in cls._error_chain(error):
            if isinstance(cause, TimeoutError):
                return True
            text = str(cause).lower()
            if "timed out" in text or "таймаут" in text or "deadline" in text:
                return True
        return False

    def _has_images(self) -> bool:
        return any(self._content_text(message.get("content"))[1]
                   for message in self.messages if message.get("role") == "user")

    def _replace_failed_images(self) -> bool:

        for message in reversed(self.messages):
            content = message.get("content")
            text, had_images = self._content_text(content)
            if message.get("role") != "user" or not had_images:
                continue
            draw = bool(re.search(
                r"нарисуй|нарисовать|перерисуй|дорисуй|арт\b|imagine|"
                r"в\s+(?:этой|такой|подобной)\s+стил|стилистик|"
                r"в\s+манере|по\s+образц|как\s+на\s+(?:этой\s+)?"
                r"(?:картинк|фото)|"
                r"(?:того|этого|ту|эту)\s+же\s+"
                r"(?:персонаж|геро|человек|девушк|парен|лиц|образ|поз)|"
                r"(?:в|из)\s+(?:этой|той)\s+поз|"
                r"убери\s+(?:фон|надпис)|from_last_image|hold\s*=",
                text or "", re.I))
            if draw:
                note = (
                    "\n\n[Изображение есть как образец для рисования, но в "
                    "языковую модель не ушло (нет зрения/mmproj). Пиксели "
                    "смотреть не надо: зови imagine(from_last_image=True, "
                    "hold=\"style\") для другого сюжета в этой манере, "
                    "hold=\"character\" для того же персонажа, "
                    "hold=\"structure\" для той же позы, или "
                    "from_last_image=True без hold / edit=True — по смыслу "
                    "просьбы. Не говори, что картинки нет.]")
            else:
                note = (
                    "\n\n[Изображение получено, но не дошло до модели. "
                    "Его содержимое недоступно: не описывай картинку и прямо "
                    "скажи собеседнику, что ты её не видишь.]")
            message["content"] = (text + note).strip()
            self._turn_input += "\n[Изображение получено, но не дошло до модели]"
            return True
        return False

    @staticmethod
    def _mixed_cjk(text: str) -> bool:
        return bool(CJK_RE.search(text or "") and CYRILLIC_RE.search(text or ""))

    def _regenerate_russian(self, bad: str, english: bool = False):
        if english:
            log.warning("ответ целиком по-английски — переписываю по-русски")
            ask = ("Предыдущий ответ написан по-английски, а разговор идёт "
                   "по-русски. Перепиши его по-русски целиком: тот же смысл "
                   "и объём, без новых фактов. Код, команды, пути и названия "
                   "оставь как есть. Выведи только ответ.")
        else:
            log.warning("в русском ответе обнаружены CJK-символы, регенерирую")
            ask = ("Перепиши предыдущий ответ на чистом русском без "
                   "CJK-символов. Сохрани смысл, не добавляй новых фактов.")
        messages = self._with_tail(self.messages) + [
            {"role": "assistant", "content": bad},


            {"role": "user", "content": ask},
        ]
        if english and time.monotonic() >= self._turn_deadline:
            return None
        try:
            fixed = self.llm.chat(messages, **self._aux_tools(), preset="exact",
                                  temperature=0.1,
                                  deadline=self._turn_deadline)
        except LLMError as error:
            if not english:
                raise
            log.warning("перевод ответа не удался: %s", error)
            return None


        if english and (not (fixed.content or "").strip()
                        or language.mostly_english(fixed.content)):
            return None
        return fixed

    def _english_answer(self, text: str) -> bool:

        if language.WANTS_ENGLISH.search(self._turn_input or ""):
            return False
        return language.mostly_english(text)

    def _turn_known(self) -> str:

        parts: list[str] = []
        for message in reversed(self.messages):
            text, _ = self._content_text(message.get("content"))
            parts.append(text)
            if message.get("role") == "user" and not text.startswith("[Служебно"):
                break


        names = list(getattr(self.registry, "tools", {}) or {})
        try:
            entry = (getattr(self.registry, "plugins", {}) or {}).get("skills")
            skills = getattr(entry, "instance", None) if entry else None
            if skills is not None:
                names += [str(s.name) for s in skills.all()]
        except Exception as error:                       # noqa: BLE001
            log.debug("имена навыков не собраны: %s", error)

        parts.extend(names)
        return "\n".join(parts)

    def _proofread_on(self) -> bool:

        profile = getattr(type(self.llm), "_profile", None)
        return bool(getattr(profile, "proofread", False))

    def _learned_path(self) -> Path | None:
        home = getattr(getattr(self.cfg, "paths", None), "home", None)
        return Path(home) / "words_ok.txt" if home else None

    def _fix_stray_english(self, text: str, turn) -> str:

        if (not text or language.WANTS_ENGLISH.search(self._turn_input or "")
                or language.exact_copy(text, self._turn_input)):
            return text
        from ely.core.store import is_game_session
        game = is_game_session(self.session_id)
        prose, suffix = russian_text.mend_parts(text, self._turn_input, game=game)
        return self._review_words(prose, turn, game) + suffix

    def _review_words(self, text: str, turn, game: bool) -> str:
        english = language.stray_english(text, self._turn_known(), strict=game)
        russian: list[str] = []
        options: dict[str, list[str]] = {}
        learned_path = self._learned_path()
        if self._proofread_on():
            russian = language.unknown_words(
                text, learned=language.load_learned(learned_path))
            options = language.suggestions(russian)
            russian = [w for w in russian if options.get(w) or w[:1].isupper()]
        if not (english or russian) or time.monotonic() >= self._turn_deadline:
            return text
        ask = russian_text.word_task(english, russian, options)
        try:
            reply = self.llm.chat(
                self._with_tail(self.messages)
                + [{"role": "assistant", "content": text},
                   {"role": "user", "content": ask}],
                **self._aux_tools(), preset="exact", temperature=0.1, max_tokens=160,
                deadline=self._turn_deadline)
        except LLMError as error:
            log.warning("проверка слов не удалась: %s", error)
            return text
        words = english + russian
        table = language.parse_replacements(reply.content or "", words,
                                            {w: options.get(w, []) for w in russian})
        language.remember_learned(
            learned_path, [w for w in language.parse_accepted(
                reply.content or "", russian) if w[:1].isupper()])
        if not table:
            return text
        turn.notes.append("слова исправлены: " + ", ".join(
            f"{k} → {v}" for k, v in table.items()))
        return language.apply_replacements(text, table, quoted_from=self._turn_input or "")

    def _strip_echo(self, text: str) -> tuple[str, bool]:

        if not text:
            return text, False
        tail_lines = {line.strip() for line in (getattr(self, "_tail", "") or "")
                      .splitlines() if len(line.strip()) >= 12}
        kept: list[str] = []
        echoed = False
        for line in text.splitlines():
            if line.strip() in tail_lines:
                echoed = True
                continue
            kept.append(line)
        cleaned = "\n".join(kept)
        asked = self._turn_input or ""
        while asked.startswith("[") and "]\n" in asked:
            asked = asked.split("]\n", 1)[1]
        asked = asked.strip()


        whole = re.compile(r"(?:^|\n)[ \t]*" + re.escape(asked) + r"[ \t]*(?=\n|$)")
        if len(asked) >= 40 and whole.search(cleaned):
            cleaned = whole.sub("\n", cleaned)
            echoed = True
        cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
        return cleaned, echoed

    @staticmethod
    def _clean_service_blocks(text: str) -> str:
        paragraphs = text.split("\n\n")
        markers = ("контекст сохранён", "кандидаты в факты", "кандидатов в память")
        clean = [part for part in paragraphs
                 if not any(marker in part.lower() for marker in markers)]
        if len(clean) != len(paragraphs):
            log.info("служебный блок памяти удалён из ответа")
        return "\n\n".join(clean).strip()

    def _tool_is_stuck(self, name: str) -> bool:
        history = self._tool_results.get(name, [])
        if len(history) < BARREN_TOOL_LIMIT:
            return False
        markers = ("ничего не нашлось", "ошибка", "отменено", "запрещено",
                   "пустой запрос", "не удалось")
        return all(any(marker in result.lower() for marker in markers)
                   for result in history[-BARREN_TOOL_LIMIT:])


    def _run_tool(self, name: str, args: dict, *, unattended: bool = False,
                  allowed_commands: set[str] | None = None) -> str:
        check = getattr(self, "_source_check", None)
        if check and check.discussion and name in _FACT_WRITES:
            return "Это обсуждение идеи. Ответь собеседнику без записи в память."
        if (allowed := getattr(self, "tool_allowlist", None)) is not None and name not in allowed:
            return 'ЗАПРЕЩЕНО: инструмент вне прав этого внутреннего занятия'
        spec: ToolSpec | None = self.registry.tools.get(name)
        if spec is None:
            return f"ОШИБКА: инструмента '{name}' нет. Доступные: " \
                   f"{', '.join(sorted(self.active if self.tool_allowlist is None else self.active & self.tool_allowlist))}"
        if not will_tool_allowed(self.session_id, name):
            return ("ЗАПРЕЩЕНО: это автономное занятие имеет узкий набор "
                    "инструментов. Лаборатория работает через sandbox_run, "
                    "учёба — через research/web_fetch; обходить их нельзя.")


        fixed = salvage_args(spec.params, args)
        if fixed is not args:
            log.warning("%s: аргументы достала из хвоста не по JSON: %s",
                        name, ", ".join(sorted(set(fixed) - set(args))))
            args = fixed

        caption = getattr(self, "_photo_caption", None)
        if name == "imagine" and (caption is not None or "[Изображение передано" in self._turn_input or
                                  "[Изображение получено" in self._turn_input or
                                  "[Изображение было" in self._turn_input):
            from .vision import image_requested
            if not image_requested(caption if caption is not None else self._turn_input):
                return ("ОТМЕНЕНО: вложенное изображение само по себе не является "
                        "просьбой о генерации. Ответь по реально переданным пикселям "
                        "или скажи, что не видишь; imagine вызывай только по явной "
                        "просьбе.")


        allowed = GUEST_TOOLS if self.role is Role.GUEST else \
            MODERATOR_TOOLS if self.role is Role.MODERATOR else None
        if allowed is not None and name not in allowed:
            log.warning("роль %s в %s пыталась вызвать %s",
                        self.role.value, self.scope, name)
            return ("ЗАПРЕЩЕНО: этого инструмента нет у собеседника с такими "
                    "правами. Можно разговаривать, искать в интернете и "
                    "рисовать; доступ к произвольным файлам, терминалу, коду, "
                    "конфигу и чужой памяти закрыт.")


        ev = self._emit("tool.pre", tool=name, session=self.session_id, args=args, risk=spec.risk.value,
                           side_effects=spec.side_effects, scope=self.scope,
                           hook_timeout=TOOL_PRE_HOOKS)
        if ev.cancelled:
            self.notify("tool_blocked", {"tool": name, "reason": ev.reason})


            self._emit("tool.post", tool=name, session=self.session_id, args=args, ok=False,
                          result=f"ОТМЕНЕНО: {ev.reason}", blocked=True,
                          scope=self.scope)
            return f"ОТМЕНЕНО: {ev.reason}"


        def blocked(code, message):
            self._emit("tool.blocked", tool=name, session=self.session_id, scope=self.scope,
                       gate=code, blocked=True, ok=False)
            return message

        if unattended and spec.risk is Risk.DANGER:
            command = str(args.get("command") or args.get("cmd") or "")
            if not self._background_command_allowed(command, allowed_commands or set()):
                return blocked("background", "ОТМЕНЕНО: фоновая политика не разрешает эту команду")
            verdict = self.safety.command(command)
            if verdict.level is Level.DENY:
                return blocked("policy", f"ЗАПРЕЩЕНО: {verdict.reason}")
        elif self.role is Role.MODERATOR and name in MODERATOR_OPERATIONS:


            verdict = self.safety.command("")
        else:
            verdict = self._judge(spec, args)
        if verdict.level is Level.DENY:
            return blocked("policy", f"ЗАПРЕЩЕНО: {verdict.reason}")
        if verdict.level is Level.CONFIRM:
            preview = self._describe(name, args)
            if not self.approve(preview, verdict.reason):
                return blocked("declined", f"ОТКЛОНЕНО пользователем: {preview}")


        try:
            args = validate_tool_args(spec.params, args)
        except TypeError as e:
            self._emit("tool.post", tool=name, session=self.session_id, args=args, ok=False, result=str(e),
                          side_effects=spec.side_effects, scope=self.scope)
            return f"ОШИБКА аргументов {name}: {e}. Проверь схему инструмента."
        self.notify("tool_start", {"tool": name, "args": args})
        ev = self._emit('tool.executing', tool=name, session=self.session_id, args=args,
                        risk=spec.risk.value, side_effects=spec.side_effects, scope=self.scope)
        if ev.cancelled:
            return blocked("execution", f'ОТМЕНЕНО: {ev.reason}')
        try:
            from .process import cancellation
            with cancellation(self.abort):
                out = spec.fn(**args)
            text = out if isinstance(out, str) else json.dumps(out, ensure_ascii=False)
            if self.cfg.safety.redact_secrets:
                text = Safety.redact(text)


            ev = self._emit("tool.post", tool=name, session=self.session_id, args=args, ok=True,
                               result=text, side_effects=spec.side_effects,
                               scope=self.scope,


                               hook_timeout=6.0)


            changed = str(ev.get("result") or "") if ev is not None else ""
            if changed and changed != text:
                text = changed
            self.notify("tool_done", {"tool": name, "ok": True})
            self.store.log(self.history_id, "tool", text[:4000], tool_name=name)
            return self._offload_tool_result(name, text, args)
        except Exception as e:
            self._emit("tool.post", tool=name, session=self.session_id, args=args, ok=False, result=str(e),
                          side_effects=spec.side_effects, scope=self.scope)
            self.notify("tool_done", {"tool": name, "ok": False})
            return f"ОШИБКА {name}: {e}"

    def _is_skill_material(self, args: dict | None) -> bool:

        if not args:
            return False
        root = getattr(self.cfg.paths, "skills", None)
        if root is None:
            return False
        try:
            root = Path(root).resolve()
        except OSError:
            return False
        for key in ("path", "file", "filename", "target"):
            value = args.get(key)
            if not isinstance(value, str) or not value.strip():
                continue
            try:
                candidate = Path(value).expanduser().resolve()
            except (OSError, RuntimeError):
                continue
            if candidate == root or root in candidate.parents:
                return True
        return False

    def _offload_tool_result(self, name: str, text: str,
                             args: dict | None = None) -> str:

        if name in INLINE_RESULT_TOOLS or self._is_skill_material(args):
            return text
        threshold = max(1000, int(getattr(
            self.cfg.agent, "tool_result_threshold", 6000)))
        if len(text) <= threshold:
            return text
        root = Path(self.cfg.paths.scratch) / "tool-results"
        root.mkdir(parents=True, exist_ok=True)
        safe_session = re.sub(r"[^A-Za-z0-9_.-]", "_", self.session_id)[:80]
        path = root / f"{safe_session}-{int(time.time() * 1000)}-{name}.txt"
        path.write_text(text, encoding="utf-8")
        preview_size = max(200, int(getattr(
            self.cfg.agent, "tool_result_preview", 900)))
        preview = text[:preview_size].rstrip()
        lines = text.count("\n") + 1
        return ("[ТЯЖЁЛЫЙ РЕЗУЛЬТАТ ВЫГРУЖЕН]\n"
                f"Что: полный результат инструмента {name}.\n"
                f"Объём: {len(text)} символов, {lines} строк.\n"
                f"Первоисточник: {path}\n"
                "Если нужны детали, читай первоисточник через read_file "
                "точечными диапазонами; не повторяй исходный вызов.\n"
                f"Начало результата:\n{preview}")

    @staticmethod
    def _background_command_allowed(command: str, allowlist: set[str]) -> bool:

        if not command or re.search(r"[;&|`<>\n\r]|\$\(", command):
            return False
        try:
            parts = shlex.split(command)
        except ValueError:
            return False
        if not parts:
            return False
        for allowed in allowlist:
            want = allowed.split()
            if want and parts[:len(want)] == want:
                return True
        return False

    def _judge(self, spec: ToolSpec, args: dict):
        if spec.risk is Risk.DANGER:
            cmd = str(args.get("command") or args.get("cmd")
                      or json.dumps(args, ensure_ascii=False))
            return self.safety.danger(cmd)
        if spec.risk is Risk.WRITE:
            target = args.get("path") or args.get("file") or ""
            return self.safety.write(target) if target else self.safety.command(str(args))
        return self.safety.command("")

    @staticmethod
    def _describe(name: str, args: dict) -> str:
        short = {k: (v[:200] + "…" if isinstance(v, str) and len(v) > 200 else v)
                 for k, v in args.items()}
        return f"{name}({json.dumps(short, ensure_ascii=False)})"


    RESUME_BUDGET = 30_000

    def _widen_to_budget(self, everything: list[dict],
                         tail: list[dict]) -> list[dict]:

        def size(message: dict) -> int:
            return len(str(message.get("content") or ""))

        used = sum(size(m) for m in tail)
        if used >= self.RESUME_BUDGET or len(tail) >= len(everything):
            return tail
        wider = list(tail)
        for message in reversed(everything[:len(everything) - len(tail)]):
            cost = size(message)
            if used + cost > self.RESUME_BUDGET:
                break
            wider.insert(0, message)
            used += cost
        return wider

    def _journal_pending(self) -> bool:
        from .store import is_game_session
        return is_game_session(self.history_id) and pending(self.store.db, self.history_id) is not None

    def resume_from_journal(self, limit: int | None = None) -> int:
        if self._journal_pending():
            reconcile(self.store.db, self.journal)
            self.messages = []

        limit = self.cfg.agent.resume_last if limit is None else limit
        if self.history_id == "web-local":
            restore_panel(self.store, self.journal, self.history_scope)
        restored = self.journal.messages()
        total = len(restored)
        if limit and total > limit:
            restored = restored[-limit:]


            restored = self._widen_to_budget(self.journal.messages(), restored)


            while restored and restored[0].get("role") == "tool":
                restored.pop(0)


            restored.insert(0, {
                "role": "user",
                "content": (f"[Продолжение разговора. Выше было ещё "
                            f"{total - len(restored)} сообщений — они не в "
                            f"контексте, но сохранены. Нужна подробность "
                            f"оттуда — ищи через recall, не выдумывай и "
                            f"не переспрашивай то, что можно найти.]")})
        if restored:
            self.messages = restored
        return len(restored)

    def close(self) -> None:
        self.bus.off(self._subscription_owner)
        if not self._journal_pending():
            self.journal.complete()
        self.bus.emit("session.end", session=self.session_id)
