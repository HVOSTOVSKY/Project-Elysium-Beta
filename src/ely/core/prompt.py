"""Build the system instructions and a separate per-turn context."""

from __future__ import annotations

import json
import logging
import platform
import re
from datetime import datetime

from ..hardware import memory
from ..i18n import pack, profile_locale
from .autonomy import filter_session_tools
from .dialogue import RULES as DIALOGUE_RULES
from .scope import active_table, current_session
from .store import is_game_session

PROMPT_HOOK_TIMEOUT = 5.0


def _card_text(value: str, limit: int) -> str:
    flat = " ".join(str(value).split())
    return re.sub(
        r"##+|```+|<\||\|>|\b(?:system|assistant|user|developer|tool)\s*:",
        " ",
        flat,
        flags=re.IGNORECASE,
    ).strip()[:limit]


class PromptBuilder:
    def __init__(self, cfg, store, registry, skills=None):
        self.cfg = cfg
        self.store = store
        self.registry = registry
        self.skills = skills

    def build(
        self, scope: str = "default", role: str = "admin", session: str = ""
    ) -> str:

        return self.build_parts(scope, role, session)[0]

    def build_parts(
        self,
        scope: str = "default",
        role: str = "admin",
        session: str = "",
        warm: bool = False,
        said: str | None = None,
        runtime_tools: set[str] | None = None,
    ) -> tuple[str, str]:

        from .safety import GUEST_TOOLS, MODERATOR_TOOLS

        session = session or current_session()
        t = pack(self.cfg.locale)["prompt"]
        available = ({spec.name for spec in self.registry.core_tools()}
                     if runtime_tools is None else set(runtime_tools))
        names = filter_session_tools(session, available)
        if role != "admin":
            names.intersection_update(
                MODERATOR_TOOLS if role == "moderator" else GUEST_TOOLS
            )
        game = (
            is_game_session(session) or is_game_session(scope)
            or (not session and active_table(self.registry, scope))
        )
        extras, drop, tails = self._extras(scope, role, session, warm, said, names, game)
        personal = role == "admin" and not game
        parts = [t["soul"]]
        identity = getattr(self.cfg, "identity", {}) or {}
        if personal and (style := identity.get("personality")):
            parts.append(t["style_preference"] + " " + _card_text(style, 800))
        if game:
            parts.append(self._interlocutor(scope, bare=True))
        elif not {"persona", "персона"}.intersection(drop):
            parts.append(self._speaker(scope, role, identity, t))
        if personal:
            parts.append(self._soul())
        if not game and self.cfg.memory.enabled:
            if not {"facts", "факты"}.intersection(drop):
                facts = self.store.facts_block(self.cfg.memory.fact_budget, scope=scope)
                if facts:
                    parts.append(t["memory"] + "\n" + facts)
        if (personal and self.skills and "skill_load" in names
                and not {"skills", "навыки"}.intersection(drop)):
            parts.append(self._skills())
        parts.extend(extras)
        if runtime_tools is None:
            parts.append(self.tool_context(names))
        parts.append(t["rules"])
        if not game and self.cfg.locale == "ru" and not session.startswith(("will-", "cron-", "briefing-")):
            parts.append(DIALOGUE_RULES)
        if role != "admin":
            parts.append(t["moderator" if role == "moderator" else "guest"])
            if "remember" in names:
                parts.append(t["pending_memory"])
        now = datetime.now().astimezone()
        weekday = t["calendar_days"].split()[now.weekday()]
        context = [t["context"], f"{now.isoformat(timespec='minutes')} · {weekday}"]
        if personal:
            context.append(self._resources())
        return "\n\n".join(p for p in parts if p), "\n".join([*context, *tails])

    def _soul(self) -> str:
        path = self.cfg.paths.soul
        try:
            if path.is_file():
                with path.open(encoding="utf-8-sig", errors="replace") as stream:
                    return stream.read(20000).strip()
        except OSError as error:
            logging.getLogger(__name__).warning("Cannot read SOUL.md (%s)", type(error).__name__)
        return ""

    def _interlocutor(self, scope: str, bare: bool = False) -> str:
        from .scope import current_role

        language = pack(self.cfg.locale if hasattr(self, "cfg") else "ru")
        if bare or is_game_session(scope) or is_game_session(current_session()):
            return (
                "## " + language["game"]["sheet_player"] + "\n"
                "Address the player by the hero's name. Keep real-life details and outside "
                "conversations out of this game."
            )
        identity = getattr(self.cfg, "identity", {}) or {}
        return self._speaker(scope, current_role(), identity, language["prompt"])

    def _speaker(self, scope: str, role: str, identity: dict, labels: dict) -> str:
        owner = next(iter(getattr(getattr(self.cfg, "telegram", None), "admin_chats", [])), None)
        local = scope in ("web:local", "default", "desktop:local")
        is_owner = owner and scope in (f"telegram:{owner}", f"tg:{owner}")
        address = ""
        if role == "admin" and (local or is_owner):
            address = identity.get("address", "")
        if not address and scope.startswith(("telegram:", "tg:")):
            read = getattr(self.store, "user_setting", None)
            if callable(read):
                address = read(scope, "display", "")

        details = {}
        if self.cfg.memory.enabled:
            card = self.store.interlocutor(scope)
            details = {
                key: _card_text(card[key], limit)
                for key, limit in (("name", 80), ("address", 80), ("summary", 400))
                if card.get(key)
            }
            gender = card.get("gender")
            details["gender"] = gender if gender in ("male", "female") else "unknown"
            if persona := self.store.persona(scope).get("text"):
                details["persona"] = _card_text(persona, 1200)
        if isinstance(address, str) and (clean := _card_text(address, 80)):
            details["address"] = clean
        if not details:
            return ""
        guidance = [labels["speaker"]]
        if details.get("gender", "unknown") == "unknown":
            guidance.append(labels["neutral_address"])
        return " ".join(guidance) + "\n" + json.dumps(details, ensure_ascii=False)

    def _skills(self) -> str:
        if self.skills is None or not (index := self.skills.index_block()):
            return ""
        locale = profile_locale(getattr(self, "cfg", None))
        return pack(locale)["prompt"]["skill_guide"] + "\n" + index

    def _resources(self) -> str:
        total, free = memory()
        return f"{platform.system()} · Python {platform.python_version()} · RAM {free}/{total} MiB"

    def tool_context(self, names: set[str]) -> str:
        labels = pack(self.cfg.locale)["prompt"]
        if not names:
            return labels["no_tools"]
        block = labels["tools"] + " · " + ", ".join(sorted(names))
        if "research" in names and "web_search" in self.registry.tools:
            block += "\n\n" + labels["research"]
        return block

    def _extras(
        self,
        scope: str,
        role: str,
        session: str = "",
        warm: bool = False,
        said: str | None = None,
        tools: set[str] | None = None,
        game: bool = False,
    ) -> tuple[list[str], set[str], list[str]]:

        ctx = getattr(self.registry, "ctx", None)
        bus = getattr(ctx, "bus", None)
        if bus is None:
            return [], set(), []

        ev = bus.emit(
            "prompt.build",
            scope=scope,
            role=role,
            session=session,
            tools=sorted(tools or ()),
            chunks=[],
            drop=[],
            tail=[],
            warm=warm,
            said=said,
            hook_timeout=PROMPT_HOOK_TIMEOUT,
            hook_owners=frozenset({"gm"}) if game else None,
        )
        chunks = (ev.get("chunks") if ev is not None else None) or []
        drop = (ev.get("drop") if ev is not None else None) or []
        tails = (ev.get("tail") if ev is not None else None) or []
        return (
            [str(k) for k in chunks if str(k).strip()],
            {str(r) for r in drop},
            [str(k) for k in tails if str(k).strip()],
        )

    def report(self, llm) -> dict:
        text = self.build()
        total = llm.count(text)
        return {
            "chars": len(text),
            "tokens": total,
            "share": round(total / self.cfg.model.ctx * 100, 1),
            "over_budget": total > self.cfg.model.ctx * 0.08,
        }
