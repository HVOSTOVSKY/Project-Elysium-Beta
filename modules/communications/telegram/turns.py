"""Telegram turn admission, with cancellation scoped to the current request."""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from threading import Event
from time import time

from ely.core.initiative import delivered
from ely.core.loop import AgentBusy
from ely.core.work import input_context

IDLE_EVICT = 720
log = logging.getLogger(__name__)


@dataclass
class Job:
    chat_id: int
    text: str
    message_id: int
    label: str
    images: list = field(default_factory=list)
    queued_at: float = field(default_factory=time)
    thread: int | None = None
    run: object = None
    voice: bool = False
    own: bool = False
    shared: bool = False
    recover_work_id: int = 0
    answer: str = ""
    stop: Event | None = None
    agent: object = None
    session: str | None = None
    notice: bool = False
    spoke: bool = False
    preview: object = None
    authorized: Callable[[], bool] | None = None
    moderator: bool = False
    reference_ids: dict[int, str] | None = None

    def cancel(self, force=False):
        if self.stop:
            self.stop.set()
        agent = self.agent
        if force and hasattr(agent, "force_stop"):
            agent.force_stop()


class Turns:
    def _evict_idle(self, chat=None):
        """Expire idle Telegram sessions without blocking an active turn."""
        if chat is None:
            chat = getattr(self, "conversations", None)
        lock = chat.lock if chat is not None else self._agents_lock
        agents = chat.agents if chat is not None else self.agents
        if not lock.acquire(blocking=False):
            return
        expired = []
        try:
            now = time()
            for key, entry in list(agents.items()):
                if chat is not None and not (
                    isinstance(key, str)
                    and key.startswith(("telegram:", "tg:"))
                    or isinstance(key, tuple)
                    and key[:1] in (("owner",), ("moderator",))
                ):
                    continue
                agent, started = entry if isinstance(entry, tuple) else (entry, 0)
                last = max(started, getattr(agent, "last_active", 0) or 0)
                if (
                    last
                    and now - last > IDLE_EVICT
                    and not getattr(agent, "busy", False)
                ):
                    del agents[key]
                    expired.append(agent)
        finally:
            lock.release()
        for agent in expired:
            try:
                agent.close()
            except Exception as exc:
                log.warning("Telegram session cleanup failed · %s", type(exc).__name__)

    def _agent_for(self, chat_id, thread=None):
        chat = self.conversation.get(None) or self.conversations
        scope = f"telegram:{chat_id}" + (f"#t{thread}" if thread else "")
        job = self.active_turn.get()
        session = job.session if job else None
        key = ("owner", session) if session else scope
        role = "admin" if session else "guest"
        if job and job.moderator:
            key = ("moderator", scope)
            role = "moderator"
        if job and job.shared:
            previous = chat.agents.pop(key, None)
            if previous is not None:
                previous.close()
            panel = chat.app.registry.channels["local_web"]
            agent = chat.app.agent(
                scope=scope, role=role, session_id=session,
                shared_history=(panel.WEB_SESSION, f"tg:{chat_id}"),
                should_stop=self._stopping, on_event=self._turn_event,
            )
            try:
                agent.resume_from_journal()
            except Exception:
                agent.close()
                raise
            return agent
        if key not in chat.agents:
            chat.agents[key] = chat.app.agent(
                scope=scope,
                role=role,
                session_id=session,
                should_stop=self._stopping,
                on_event=self._turn_event,
            )
            if session and hasattr(chat.agents[key], "resume_from_journal"):
                chat.agents[key].resume_from_journal()
        return chat.agents[key]

    def _turn_event(self, kind, data):
        job = self.active_turn.get()
        if kind == "text_delta" and job and job.preview and job.agent:
            job.preview.update(data.get("text") or "")

    def _stopping(self):
        job = self.active_turn.get()
        return bool(job and (
            (job.stop and job.stop.is_set()) or (job.authorized and not job.authorized())
        ))

    def _on_command(self, chat_id, text, message_id, *, active=None):
        if text not in ("/stop", "/forcestop"):
            return False
        if active is not None:
            if active.chat_id != chat_id:
                return False
            active.cancel(force=text == "/forcestop")
        else:
            self.cancelled.add(f"tg:{chat_id}")
        return True

    def _handle(self, job):
        if not job.shared:
            return self._ask_agent(job, self._agent_for(job.chat_id, job.thread))
        panel = self.conversation.get().app.registry.channels["local_web"]
        lock = panel.unified_lock()
        while not lock.acquire(timeout=0.05):
            if self._stopping():
                return True
        try:
            if self._stopping():
                return True
            agent = self._agent_for(job.chat_id, job.thread)
            try:
                return self._ask_agent(job, agent)
            finally:
                agent.close()
        finally:
            lock.release()

    def _ask_agent(self, job, agent):
        while True:
            cancelled = (
                job.stop.is_set() if job.stop else f"tg:{job.chat_id}" in self.cancelled
            )
            if cancelled or (job.authorized and not job.authorized()):
                return True
            if not getattr(agent, "busy", False):
                if job.run is not None:
                    job.answer = job.run() or ""
                    return True
                job.agent = agent
                try:
                    if job.preview:
                        agent.stream_text = job.preview.allowed()
                    result = (
                        agent.ask(job.text, images=job.images)
                        if job.images
                        else agent.ask(job.text)
                    )
                except AgentBusy:
                    pass
                else:
                    job.answer = "" if job.own and delivered(result) else result.text
                    return True
                finally:
                    job.agent = None
                    if job.preview:
                        agent.stream_text = False
            if job.stop is None:
                self.jobs.put(job)
                return False
            job.stop.wait(0.05)

    def reply_turn(self, chat, text, *, images=None):
        room, message = self.incoming.get()
        job = self.active_turn.get() or Job(
            int(room), text, message or 0, "", stop=Event()
        )
        if images and (job.session or job.moderator):
            raise ValueError("Photo input requires a guest session")
        job.text = text
        job.images = images or []
        token = self.conversation.set(chat)
        try:
            with input_context("telegram" if job.session else "", job.recover_work_id):
                self._handle(job)
            return job.answer if job.own else job.answer or chat.ui["error"]
        finally:
            job.images = []
            self.conversation.reset(token)
