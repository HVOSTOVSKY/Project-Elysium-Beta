'Elysium'
from __future__ import annotations

import re
from typing import Any

PERSONAL = frozenset({"longread", "daily_evening", "daily_time", "morning_toggle", "morning_time"})
SHARED = frozenset({"router_mode", "approvals", "solo", "progress", "stream", "verbosity",
                    "digest_swap", "voice_reply", "flag", "daily_promises", "morning_raise"})
ROUTER_MODES = ("preset", "ask", "auto", "off")
VERBOSITY = ("коротко", "обычно", "подробно")

class TelegramMore:
    """Expose game, studio and settings actions through LocalWebPlugin."""

    app: Any
    log: Any

    _tg_parties: Any
    _imagine: Any
    _imagine_call: Any

    def _loras(self, raw: str) -> str:
        """Parse registered name and weight pairs with weights between -2 and 2."""
        if not raw.strip():
            return ""
        known = {e.name for e in self._imagine().registry.loras()} | {
            e.title for e in self._imagine().registry.loras() if e.title}
        out = []

        for part in self._imagine().split_loras(raw):
            got = re.match(r"^(.*?):\s*(-?\d+(?:\.\d+)?)\s*$", part.strip())
            name, weight = (got.group(1).strip(), got.group(2)) if got else (part.strip(), "")
            if name not in known:
                raise ValueError(f"нет такой LoRA: {name[:60]}")
            if weight:
                out.append(f"{name}:{max(-2.0, min(2.0, float(weight))):g}")
            else:
                out.append(name)
        return ",".join(out[:6])

    def _tg(self) -> Any:
        telegram = self.app.registry.channels.get("telegram")
        if telegram is None or getattr(telegram, "menu", None) is None:
            raise ValueError("Telegram-канал не загружен")
        return telegram

    def telegram_settings(self, auth: dict, _data: dict) -> dict:
        tg = self._tg()
        menu = tg.menu
        chat_id = str(int(auth["user"]["id"]))
        scope = f"telegram:{chat_id}"
        brief = self.app.store.briefing(chat_id)
        daily = self.app.registry.plugins.get("daily")
        evening_default = str(getattr(getattr(daily, "instance", None), "evening_time", "20:30"))
        out: dict = {"personal": {
            "longread": bool(menu.scoped(scope, "auto_telegraph", False)),
            "morning_toggle": bool(brief.get("enabled")),
            "morning_time": str(brief.get("deliver_at") or "08:00"),
            "daily_evening": bool(menu.scoped(scope, "evening_enabled", True)),
            "daily_time": str(menu.scoped(scope, "evening_time", evening_default))}}
        if auth.get("owner"):
            router = menu.plugin("router")
            out["shared"] = {
                "router_mode": str(getattr(router, "mode", "") or ""),
                "approvals": str(getattr(self.app.cfg.safety, "approvals", "")),
                "solo": bool(getattr(tg, "owner_only", False)),
                "progress": bool(menu.setting("progress", True)),
                "stream": bool(menu.setting("stream", True)),
                "verbosity": str(menu.setting("verbosity", "обычно")),
                "digest_swap": bool(menu.setting("digest_swap_model", False)),
                "voice_reply": bool(menu.setting("voice_reply", True)),
                "daily_promises": bool(menu.setting("daily_promises", True)),
                "morning_raise": bool(menu.setting("morning_raise_model", True))}
            out["flags"] = [{"key": k, "label": label, "about": about, "on": bool(menu.plugin_flag(k))}
                            for k, label, about in menu.FLAG_SYSTEMS]
            out["access"] = [{k: row.get(k) for k in ("chat_id", "label", "note", "status")}
                             for row in self.app.store.access_list()
                             if row.get("status") in ("pending", "approved")][:40]
        return out

    def telegram_setting(self, auth: dict, data: dict) -> dict:
        key, value = str(data.get("key") or ""), str(data.get("value") or "")
        if key in SHARED and not auth.get("owner"):
            raise ValueError("эта настройка общая — её меняет хозяин")
        if key not in PERSONAL | SHARED:
            raise ValueError("нет такой настройки")
        if key == "router_mode" and value not in ROUTER_MODES:
            raise ValueError("нет такого режима")
        if key.endswith("_time") and not _clock(value):
            raise ValueError("время — ЧЧ:ММ")
        if key == "verbosity":

            menu = self._tg().menu
            if value not in VERBOSITY:
                raise ValueError("нет такой длины")
            menu.set_setting("verbosity", value)
            return {"result": f"Длина ответов: {value}"}
        answer, _screen = self._tg().menu.apply_setting(key, value, f"telegram:{int(auth['user']['id'])}")
        return {"result": answer}

    def telegram_access(self, _auth: dict, data: dict) -> dict:
        chat = str(data.get("chat_id") or "")
        if not chat.lstrip("-").isdigit():
            raise ValueError("не указан чат")
        return {"result": self._tg().access_decide(chat, str(data.get("action") or ""))}

    def telegram_fresh(self, auth: dict, _data: dict) -> dict:
        """Reset the current user's conversation as the /menu button does."""
        tg = self._tg()
        conversations = getattr(tg, "conversations", None)
        if conversations:
            with conversations.lock:
                agent = conversations.agents.pop(f"telegram:{int(auth['user']['id'])}", None)
                if agent:
                    agent.close()
        return {"result": "Начали заново"}

    def telegram_news(self, auth: dict, _data: dict) -> dict:
        from ely.i18n import profile_locale
        from ely.news import for_reader
        lang = profile_locale(getattr(self.app, "cfg", None))
        return {"versions": [{"version": v, "date": d, "entries": e}
                             for v, d, e in for_reader(bool(auth.get("owner")), limit=4, locale=lang)]}

def _clock(value: str) -> bool:
    hours, _, minutes = value.partition(":")
    return (hours.isdigit() and minutes.isdigit() and len(minutes) == 2
            and int(hours) < 24 and int(minutes) < 60)
