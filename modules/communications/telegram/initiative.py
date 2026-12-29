"""Keep confirmed initiative text in the chat and suppress a second delivery."""

from ely.core.initiative import DELIVERED, OPENERS, delivered
from ely.core.personal import owner_chat_id
from ely.kernel import hook

__all__ = ["InitiativeDelivery", "delivered"]

_ACKNOWLEDGED = {
    "OK",
    "отправлено",
    "отправлено с картинкой",
    "отправлено, картинка уже была в чате",
    "текст отправлен, картинки по этому пути нет",
    "текст отправлен, файл передавать нельзя",
}


class InitiativeDelivery:
    def _at_table(self, chat_id):
        queue = getattr(self, "work_queue", None)
        return bool(queue and queue.seated(str(chat_id)))

    def initiative_available(self):
        queue = getattr(self, "work_queue", None)
        owner = owner_chat_id(self)
        return bool(owner and queue and queue.initiative_allowed(str(owner)))

    def initiate(self, text, chat_id=None):
        queue = getattr(self, "work_queue", None)
        owner = owner_chat_id(self)
        if not owner or not queue or (chat_id is not None and str(chat_id) != str(owner)):
            return False
        return queue.enqueue_initiative(str(owner), text)

    @property
    def _receipts(self):
        return self.__dict__.setdefault("_initiative_delivery", {})

    @hook("turn.start", priority=8)
    def initiative_started(self, ev):
        turn_id = ev.get("turn_id")
        if not turn_id:
            return
        self.__dict__.setdefault("_sent_turns", {}).setdefault(turn_id, set())
        if str(ev.get("text") or "").startswith(OPENERS):
            self._receipts[turn_id] = []

    @hook("tool.post", priority=90)
    def initiative_sent(self, ev):
        pending = self._receipts.get(ev.get("turn_id"))
        if (
            pending is None
            or not ev.get("ok")
            or ev.get("tool") not in {"tell_owner", "telegram_notify"}
        ):
            return
        result = str(ev.get("result") or "")
        if result not in _ACKNOWLEDGED and not result.startswith(
            "текст отправлен, картинка не ушла:"
        ):
            return
        args = ev.get("args") or {}
        owner = self._owner()
        if not owner or str(args.get("chat_id") or owner) != owner:
            return
        text = str(args.get("text") or "").strip()
        if text and text not in pending:
            pending.append(text)

    @hook("turn.finishing", priority=90)
    def initiative_finished(self, ev):
        if receipts := self._receipts.get(ev.get("turn_id")):
            ev.data["text"] = "\n\n".join(receipts)

    @hook("turn.end", priority=90)
    def initiative_ended(self, ev):
        if self._receipts.pop(ev.get("turn_id"), None) and ev.get("turn") is not None:
            ev.get("turn").notes.append(DELIVERED)

    @hook("turn.closed", priority=90)
    def initiative_closed(self, ev):
        self._sent_turns.pop(ev.get("turn_id"), None)
        self._receipts.pop(ev.get("turn_id"), None)
