'Elysium'
from __future__ import annotations

import logging
import threading
from hashlib import sha256
from typing import Any
from uuid import uuid4

from ely.core.panel_session import journal_name, start_id
from ely.core.personal import owner_chat_id, pinned_chat
from ely.core.work import input_destination

_log = logging.getLogger("ely.local_web.unified")

SERVICE_SCOPES = frozenset({"briefing", "cron", "will", "global", "cli",
                            "pulse", "lab"})

def seen_mark(agent: Any) -> int:
    """Track the last shared message seen by this agent."""
    return int(getattr(agent, "_seen_mark", 0) or 0)

def set_seen(agent: Any, mark: int) -> None:
    agent._seen_mark = int(mark)

class UnifiedMixin:
    app: Any
    log: Any
    WEB_SESSION: str
    role: str
    _chat_lock: threading.Lock
    _settings_lock: threading.RLock
    CHAT_SETTINGS: str
    _jobs: dict[str, dict]
    seen_mark = staticmethod(seen_mark)

    def unified_on(self) -> bool:
        """Let the panel owner enable delivery to the configured Telegram account."""
        if getattr(self, "role", "admin") != "admin":
            return False
        try:
            tg, chat = self._owner_chat()
            setting = self.app.store.user_setting
            if chat and tg:
                if not tg.tg.enabled or tg._owner() != str(chat):
                    return False
                if setting("web:local", "unified_recipient", "") != str(chat):
                    return False
            return bool(int(setting("web:local", "unified_chat", 1) or 0))
        except Exception as error:                       # noqa: BLE001
            _log.warning("единый разговор: тумблер не прочёлся: %s", error)
            return False

    def set_unified(self, on: bool) -> dict:
        if getattr(self, "role", "admin") != "admin":
            raise PermissionError("Общий разговор доступен только владельцу")
        tg, chat = self._owner_chat()
        recipient = str(chat) if on is True and chat and tg and tg.tg.enabled and tg._owner() == str(chat) else ""
        with self._settings_lock, self.app.store.db.transaction("unified chat"):
            self.app.store.set_user_setting("web:local", "unified_recipient", recipient)
            self.app.store.set_user_setting("web:local", "unified_chat", int(on is True))
            self.app.store.set_user_setting("web:local", "mirror_epoch", uuid4().hex)
            linked = recipient and pinned_chat(tg, "owner_work_chat") == f"telegram:{recipient}"
            self.app.store.set_user_setting("web:local", "unified_link", uuid4().hex if linked else "")
        return {"unified": self.unified_on()}

    def expire_conversation(self):
        """Even an empty reset must expire pending desktop and phone requests."""
        store = self.app.store
        store.set_user_setting(self.CHAT_SETTINGS, "mirror_epoch", uuid4().hex)
        if store.user_setting(self.CHAT_SETTINGS, "unified_link", ""):
            store.set_user_setting(self.CHAT_SETTINGS, "unified_link", uuid4().hex)

    def telegram_link(self, channel, room):
        if self.WEB_SESSION != "web-local" or self.shared_destination(f"tg:{room}") != (channel, int(room)):
            return ""
        if pinned_chat(channel, "owner_work_chat") != f"telegram:{room}":
            return ""
        token = self.app.store.user_setting("web:local", "unified_link", "")
        start = start_id(self.app.store, self.WEB_SESSION, self.CHAT_SETTINGS, f"tg:{room}")
        return f"{token}:{start}" if token else ""

    def conversation_state(self):
        scope = self.owner_scope()
        start = start_id(self.app.store, self.WEB_SESSION, self.CHAT_SETTINGS, scope)
        lane = journal_name(self.WEB_SESSION, scope)
        revision = sha256(f"{lane}/{start}/{self.mirror_epoch()}".encode()).hexdigest()
        return {"mark": self.unified_mark(), "start": start, "lane": lane,
                "revision": revision, "unified": self.unified_on()}

    def conversation_snapshot(self, query):
        """Read the selected conversation with its cursor under the switch lock."""
        with self._settings_lock:
            state = self.conversation_state()
            state["unified"] = self.owner_scope().startswith("tg:")
            if (query.get("revision") != [state["revision"]]
                    or query.get("mark") != [str(state["mark"])]):
                state.update(self.chat_history(include_media=True))
            return state

    def check_conversation(self, revision):
        if revision is not None and revision != self.conversation_state()["revision"]:
            raise ValueError("The conversation changed. Refresh before sending.")

    def unified_mark(self) -> int:
        """Find the latest shared message to detect agents that need to catch up."""
        row = self.app.store.db.execute(
            "SELECT MAX(id) FROM messages WHERE session_id=?",
            (self.WEB_SESSION,)).fetchone()
        return int((row and row[0]) or 0)

    def unified_safe(self) -> int:

        try:
            return self.unified_mark()
        except Exception as error:                       # noqa: BLE001
            _log.warning("единый разговор: метка не прочлась: %s", error)
            return 0

    def _owner_chat(self) -> tuple[Any, int | None]:
        entry = self.app.registry.plugins.get("telegram")
        tg = getattr(entry, "instance", None)
        return tg, owner_chat_id(tg)

    def owner_scope(self) -> str:

        if getattr(self, "role", "admin") != "admin":
            return "web:guest"
        if not self.unified_on():
            return "web:local"
        try:
            _, chat = self._owner_chat()
        except Exception as error:                       # noqa: BLE001
            _log.warning("единый разговор: область хозяина: %s", error)
            chat = None
        return f"tg:{chat}" if chat else "web:local"

    def memory_scopes(self, scopes: list[str], labels: dict) -> list[dict]:

        owner = self.owner_scope()
        shown = [x for x in scopes if x not in SERVICE_SCOPES
                 and not (x == "web:local" and owner != "web:local")]
        return [{"scope": x, "label": labels.get(x, "") + (
            " · панель и Telegram" if x == owner != "web:local" else "")}
            for x in shown]

    def unified_lock(self) -> threading.Lock:
        """Share the panel chat lock for turns in shared history."""
        return self._chat_lock

    def mirror_epoch(self) -> str:
        return self.app.store.user_setting("web:local", "mirror_epoch", "")

    def shared_destination(self, scope, *, epoch=None):
        if not scope or not scope.startswith("tg:") or not self.unified_on():
            return None
        origin, key = input_destination()
        if origin == "web" and key:
            job = self._jobs.get(key)
            if not job or job["state"] != "running" or job.get("_chat_scope") != scope:
                return None
            epoch = job.get("_mirror_epoch")
            if epoch is None:
                return None
        tg, chat = self._owner_chat()
        if epoch is not None and epoch != self.mirror_epoch():
            return None
        if (chat and scope == f"tg:{chat}" and tg.tg.enabled and tg._owner() == str(chat)
                and self.app.store.user_setting("web:local", "unified_recipient", "") == str(chat)):
            return tg, chat
        return None

    def mirror_to_tg(self, question: str, answer: str, *, expected_scope: str, epoch: str) -> None:
        if question.lstrip().startswith("[Служебно"):
            question = ""
        try:
            for text in (f"🖥 {question.strip()}" if question.strip() else "", answer.strip()):
                if text and (dest := self.shared_destination(expected_scope, epoch=epoch)):
                    tg, chat = dest
                    tg.bot.send(chat, text, silent=True)
        except (OSError, RuntimeError, ValueError) as error:
            _log.warning("Общий чат недоступен (%s)", type(error).__name__)
