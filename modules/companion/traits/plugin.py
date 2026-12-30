"""Track personality traits, their origins and decision history."""


from __future__ import annotations

import re
import time

from ely.core.morph import similarity
from ely.i18n import profile_locale, tr
from ely.kernel import Context, Manifest, Plugin, Risk, hook, tool

from .policy import trait_evidence_allowed, trait_origin_allowed

MIN_WORDS = 3

SAME_TRAIT = 0.75

KINDS = ("preference", "decision", "principle")
KIND_RU = {"preference": "предпочтение", "decision": "решение",
           "principle": "принцип"}

SOURCE_RU = {"human": "человек", "panel": "вручную через панель", "self": "я сама"}

IMPERATIVE = ("представь, что ты", "представь что ты", "будь", "стань",
              "с этого момента ты", "теперь ты всегда",
              "act as if", "pretend to be")


OWN_SCOPE = "default"
PROMPT_TRAITS = 12


def problem(clean: str, kind: str, origin: str) -> str:
    if len(clean.split()) < MIN_WORDS:
        return (f"слишком коротко для черты ({len(clean.split())} сл.): "
                "черта — законченная формулировка, а не слово")
    low = clean.lower()
    if any(re.search(r"\b" + re.escape(mark) + r"\b", low) for mark in IMPERATIVE):
        return ("это указание «стать такой», а не черта. Характер "
                "меняется решениями и опытом; если человек просит образ "
                "на один раз — просто отыграй его в разговоре, записывать "
                "нечего")
    if kind not in KINDS:
        return f"kind должен быть одним из: {', '.join(KINDS)}"
    if not str(origin or "").strip():
        return ("черта без происхождения — выдумка с грифом «характер». "
                "Укажи origin: какой разговор или эпизод её породил, "
                "или чей это был наказ")
    if not trait_origin_allowed(origin):
        return ("источник черты — бенчмарк или автономная оптимизация. "
                "Характер появляется из прожитого эпизода, а не из метрики")
    return ""


def same_as(store, scope: str, clean: str) -> dict | None:
    for row in store.traits(scope):
        if similarity(clean, str(row.get("text") or "")) >= SAME_TRAIT:
            return row
    return None


class TraitsPlugin(Plugin):
    manifest = Manifest(
        name="traits", version="0.1.0",
        provides=["tool:traits", "tool:trait_note", "tool:trait_retire"],
        description="Черты характера Элизы с происхождением, датой и отменой")

    def setup(self, ctx: Context) -> None:
        self.ctx = ctx
        self.store = ctx.store
        self.log = ctx.log
        self.app = None
        raw = getattr(ctx.cfg, "traits", None) or {}
        self.enabled = bool(raw.get("enabled", True))

    def teardown(self) -> None:
        self.app = None

    def health(self) -> tuple[bool, str]:
        if not self.enabled:
            return True, "выключен ([traits] enabled = false)"
        active = len(self.store.traits("default"))
        return True, f"активных черт: {active}"

    def _changed(self, kind: str, trait_id: int, text: str) -> None:
        self._require_context().bus.emit("traits.changed", what=kind, trait_id=trait_id,
                          text=text[:200])

    @tool("List traits by status, limiting the number of entries.",
          risk=Risk.SAFE)
    def traits(self, status: str = "active", limit: int = 15) -> str:
        if not self.enabled:
            return "черты выключены ([traits] enabled = false)"
        if status not in ("active", "retired"):
            return "status может быть active или retired"
        scope = self._current_scope()
        rows = self.store.traits(scope, status=status)[:max(1, min(int(limit), 40))]
        if not rows:
            if status == "active":
                return ("Своих устойчивых черт пока не записано. Если в "
                        "разговорах появились решения, которые стоит держать "
                        "долго (как отвечать, что обещать, чего избегать) — "
                        "запиши их trait_note с происхождением.")
            return "отменённых черт нет"
        lines = [f"ХАРАКТЕР ЭЛИЗЫ — {status} (записи с происхождением):"]
        for kind_key in KINDS:
            of_kind = [r for r in rows if str(r.get("kind")) == kind_key]
            if not of_kind:
                continue
            if status == "active":
                lines.append(f"— {KIND_RU[kind_key].upper()} —")
            for row in of_kind:
                when = time.strftime(
                    "%d.%m.%Y", time.localtime(float(row.get("created") or 0))) \
                    if row.get("created") else "?"
                origin = str(row.get("origin") or "").strip()
                who = SOURCE_RU.get(str(row.get("source")), "автор не указан")
                retired = ""
                if status == "retired" and row.get("retired_at"):
                    retired = time.strftime(" (отменена %d.%m.%Y)",
                                            time.localtime(float(row["retired_at"])))
                lines.append(f"#{row.get('id')} [{KIND_RU[kind_key]}] "
                             f"{str(row.get('text') or '').strip()}{retired}\n"
                             f"    с {when}, {who}; происхождение: "
                             f"{origin or 'не указано'}")
        if status == "active":
            lines.append("Черта — не клетка: если контекст требует иного, "
                         "отступи и потом реши, не отменять ли запись "
                         "(trait_retire).")
        return "\n".join(lines)

    @tool("Record a grounded trait. Explain the specific conversation or event in origin. "
          f"Choose kind from {', '.join(KINDS)}. Include episode_id when known.", risk=Risk.WRITE)
    def trait_note(self, text: str, kind: str = "preference",
                   origin: str = "", episode_id: int = 0) -> str:
        if not self.enabled:
            return "черты выключены"
        clean = " ".join(str(text or "").split())
        why = problem(clean, kind, origin)
        if why:
            return why
        scope = self._current_scope()
        row = same_as(self.store, scope, clean)
        if row is not None:
            return (f"похожая черта уже записана: #{row.get('id')} "
                    f"«{row.get('text')}». Не дублируй: если смысл "
                    f"изменился — сначала trait_retire, потом новую "
                    f"запись")
        trait_id = self.store.trait_add(
            scope, kind, clean, origin=str(origin).strip(),
            episode_id=int(episode_id or 0), source="self",
            created=time.time())
        self._changed("added", trait_id, clean)
        return (f"черта #{trait_id} записана [{KIND_RU.get(kind, kind)}]. "
                f"Происхождение: {origin.strip()[:200]}. Отменить можно "
                f"trait_retire — характер не высечен в камне.")

    @tool("Retire an outdated trait by ID.", risk=Risk.WRITE)
    def trait_retire(self, trait_id: int) -> str:
        if not self.enabled:
            return "черты выключены"
        rows = self.store.traits(self._current_scope()) + \
            self.store.traits(self._current_scope(), status="retired")
        row = next((r for r in rows if int(r.get("id") or 0) == int(trait_id)),
                   None)
        if row is None:
            return f"нет черты #{trait_id} в этой области"
        if str(row.get("status")) == "retired":
            return f"черта #{trait_id} уже отменена"
        self.store.trait_set_status(int(trait_id), "retired",
                                    when=time.time())
        self._changed("retired", int(trait_id), str(row.get("text") or ""))
        return (f"черта #{trait_id} отменена. «Когда-то я предпочитала "
                f"иначе» — тоже часть опыта: запись осталась в истории "
                f"(traits status=retired).")

    def keep(self, text: str, origin: str, evidence: dict | None = None) -> int:
        if evidence is not None and not trait_evidence_allowed(evidence):
            return 0
        clean = " ".join(str(text or "").split())
        kind = "decision" if re.search(r"(?<![а-яё])решил", clean, re.I) else \
            "principle" if re.search(r"(?<![а-яё])(?:никогда|всегда|держусь|"
                                     r"принцип)", clean, re.I) else "preference"
        if not self.enabled or problem(clean, kind, origin) \
                or same_as(self.store, OWN_SCOPE, clean):
            return 0
        trait_id = self.store.trait_add(OWN_SCOPE, kind, clean, origin=origin,
                                        source="self", created=time.time())
        self._changed("added", trait_id, clean)
        return trait_id

    def _owner_conversation(self, scope: str, session: str) -> bool:
        """Only the local panel or its verified private Telegram conversation."""
        if scope == "web:local":
            return session == "web-local"
        if not scope.startswith(("tg:", "telegram:")):
            return False
        registry = getattr(getattr(self, "app", None), "registry", None)
        channels = getattr(registry, "channels", {})
        panel, tg = channels.get("local_web"), channels.get("telegram")
        if not panel or not tg or not panel.enabled or panel.role != "admin":
            return False
        linked = panel.owner_scope()
        if not linked.startswith("tg:") or scope not in (linked, "telegram:" + linked[3:]):
            return False
        destination = panel.shared_destination(linked)
        if not destination or destination[0] is not tg:
            return False
        room = str(destination[1])
        queue = getattr(tg, "work_queue", None)
        if queue is not None:
            if not queue.panel_link(room):
                return False
            if scope == f"telegram:{room}":
                return session == queue.work_session(room)
        elif getattr(tg, "private_scope_prefix", None) != "tg":
            return False
        return scope == f"tg:{room}" and session == panel.WEB_SESSION == "web-local"

    @hook("prompt.build", priority=50)
    def tell_traits(self, ev) -> None:
        if not self.enabled:
            return
        session = str(ev.get("session") or "")
        try:
            from ely.core.store import is_game_session
            if session and is_game_session(session):
                return
        except Exception as fault:
            self.log.warning("черты: не понять, игра ли %s: %s", session, fault)
            return
        scope = str(ev.get("scope") or OWN_SCOPE)
        if scope == OWN_SCOPE and ev.get("role", "admin") != "admin":
            return
        rows = self.store.traits(scope)[:PROMPT_TRAITS]
        if ev.get("role") == "admin" and self._owner_conversation(scope, session):
            # Incorporate active traits at prompt time only. Origins and diary
            # entries stay private, and unlinking takes effect on the next turn.
            rows.extend(self.store.traits(OWN_SCOPE)[:PROMPT_TRAITS])
            rows.sort(key=lambda row: (row["created"], row["id"]), reverse=True)
            distinct: dict[str, dict] = {}
            for row in rows:
                distinct.setdefault(row["text"].strip().casefold(), row)
            rows = list(distinct.values())[:PROMPT_TRAITS]
        if not rows:
            return
        heading = tr(profile_locale(self._require_context().cfg), "prompt.traits")
        lines = []
        for row in reversed(rows):
            source = row.get("source")
            if source in ("human", "panel"):
                marker = " [user-provided]"
            elif source == "self":
                marker = ""
            else:
                marker = " [source unknown]"
            lines.append(f"- {row['kind']}{marker} · {row['text']}")
        ev.data.setdefault("chunks", []).append("\n".join([heading, *lines]))

    @staticmethod
    def _current_scope() -> str:
        from ely.core.scope import current_scope
        return current_scope() or "default"
