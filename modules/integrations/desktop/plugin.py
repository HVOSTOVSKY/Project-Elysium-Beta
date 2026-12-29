"""Open desktop sites and applications and manage video and audio playback."""

from __future__ import annotations

import base64
import json
import logging
import re
import subprocess
import threading
from pathlib import Path
from typing import Any

from ely.core.store import is_game_session
from ely.i18n import profile_locale, response_language, tr
from ely.kernel import Context, Manifest, Plugin, Risk, hook, tool

from .actions import Hands, Intent, parse
from .senses import (
    CLIP_MAX,
    Senses,
    brief_words,
    mentions_clipboard,
    pc_words,
    sense_of,
    touch_of,
)
from .touch import ACCEPT_LABELS, Touch

_log = logging.getLogger("ely.desktop.plugin")

class DesktopPlugin(Plugin):
    manifest = Manifest(name="desktop", version="0.3.0",
                        provides=["service:gamesmith_steam", "hook:turn.start", "hook:prompt.build", "tool:desktop_open",
                                  "tool:youtube_play", "tool:media_control",
                                  "tool:set_volume", "tool:screen_look",
                                  "tool:screen_click", "tool:screen_type",
                                  "tool:screen_key",
                                  "tool:clipboard_read", "tool:clipboard_write",
                                  "tool:pc_status", "tool:gamesmith", "tool:gamesmith_action",
                                  "tool:gamesmith_mod", "tool:gamesmith_mod_order",
                                  "tool:gamesmith_plugin_rule", "tool:gamesmith_plugin_sort",
                                  "tool:gamesmith_game_file", "tool:gamesmith_mod_draft",
                                  "tool:gamesmith_unity_cheat"])

    def setup(self, ctx: Context) -> None:
        self.ctx = ctx
        self.log = ctx.log
        self.hands = Hands()
        self.senses = Senses(home=Path(ctx.cfg.paths.home))
        self.touch = Touch()
        self.app: Any = None
        raw = getattr(ctx.cfg, "desktop", None) or {}
        self.enabled = bool(raw.get("enabled", True))
        self._steam_stop = threading.Event()
        self._steam_wake = threading.Event()

        self.game_guard = bool(raw.get("game_guard", True))
        self._guard: Any = None

    def start(self) -> None:
        if self.enabled:
            self._steam_stop.clear()
            threading.Thread(target=self._steam_loop, name="gamesmith-steam", daemon=True).start()
            if self.game_guard:
                threading.Thread(target=self._guard_loop, name="game-guard", daemon=True).start()

    def stop(self) -> None:
        self._steam_stop.set()
        self._steam_wake.set()
        if self._guard is not None:
            self._guard.close()

    def teardown(self) -> None:
        if hasattr(self, "_steam_stop"):
            self.stop()
        super().teardown()

    def _release_for_game(self) -> str:
        models = getattr(getattr(self.app, "registry", None), "services", {}).get("models") \
            if self.app is not None else None
        if models is None:
            return "модели нет"
        got = models.release_for_game()
        return str(got.get("result") or got.get("error") or "")

    def _guard_loop(self) -> None:
        from .gameguard import Guard
        ctx = self.ctx
        if ctx is None or self._steam_stop.is_set():
            return
        home = Path(ctx.cfg.paths.home)
        self._guard = Guard(home, self._release_for_game, log=self.log)
        tick = 0
        while not self._steam_stop.wait(5):
            try:
                event = self._guard.tick()
                if event:
                    self.log.info("сторож игр: %s", event)
                tick += 1
                if tick % 24 == 0:
                    self._import_gamesmith(home)
                if tick % 6 == 0:
                    self._deliver_hints(home)
                if tick % 4320 == 36:
                    self._proton_check()
            except Exception as fault:                   # noqa: BLE001
                self.log.warning("сторож игр: %s", fault)

    def _proton_check(self) -> None:

        from . import gamesmith
        try:
            got = gamesmith._cli_json("proton", "check", timeout=90)
        except ValueError as fault:
            self.log.info("Proton: проверка не вышла: %s", fault)
            return
        if isinstance(got, dict) and (got.get("updates") or got.get("advice")):
            self.log.info("Proton: обновлений %s, советов %s, ставлю сама: %s",
                          got.get("updates"), got.get("advice"), got.get("started"))

    def _models(self):
        return getattr(getattr(self.app, "registry", None), "services", {}).get("models") \
            if self.app is not None else None

    def game_hint(self, data: dict) -> dict:
        """Answer an in-game question now or defer it until the model is available."""
        from ely.core import game_hints, heavy

        from . import gamesmith, hints
        row = game_hints.question(data)
        cfg = self._require_context().cfg
        home = Path(cfg.paths.home)
        busy = heavy.holder(home)
        models = self._models()
        if not busy and game_hints.available(models) and getattr(self.app, "llm", None):
            try:
                notes = [str(n["text"]) for n in gamesmith.public_rows("progress", row["game"], 3)
                         if isinstance(n, dict) and n.get("text")]
            except ValueError as fault:
                self.log.debug("Game notes unavailable: %s", fault)
                notes = []
            answer = game_hints.answer(self.app.llm, row, cfg, notes)
            if answer:
                hints.acknowledge(home, [row])
                return {"text": answer, "queued": False}
        hints.queue(home, row)
        status = "game_hints.busy" if busy else "game_hints.offline"
        return {"text": tr(profile_locale(cfg), status), "queued": True}

    def _deliver_hints(self, home: Path) -> None:
        """Deliver pending questions after the game closes and the model returns."""
        from ely.core import game_hints, heavy

        from . import hints
        rows = hints.pending(home)
        models = self._models()
        if not rows or heavy.holder(home) or not game_hints.available(models):
            return
        entry = getattr(self.app, "registry", None) and self.app.registry.plugins.get("local_web")
        web = getattr(entry, "instance", None)
        if web is None or getattr(web, "role", "admin") != "admin" or not getattr(web, "enabled", True):
            return
        ctx = self.ctx
        if ctx is None or self._steam_stop.is_set():
            return
        text = hints.service_text(rows, ctx.cfg)
        if self.ctx is not ctx or self._steam_stop.is_set():
            return
        if hasattr(web, "initiate_tracked"):
            web.initiate_tracked(text, lambda: hints.acknowledge(home, rows))
        elif hasattr(web, "initiate") and web.initiate(text):
            hints.acknowledge(home, rows)

    def _import_gamesmith(self, home: Path) -> None:
        """Import completed GameSmith sessions and notes into the game journal."""
        from .gameguard import save_session
        from .gamesmith import public_rows
        try:
            rows = public_rows("history", "", 5)
        except ValueError as fault:
            self.log.debug("журнал GameSmith: %s", fault)
            return
        for row in rows:
            if row.get("state") != "ended" or row.get("duration_seconds") is None:
                continue
            started = float(row["started"])
            notes: list[str] = []
            try:
                notes = [str(n["text"]) for n in public_rows("progress", row["name"], 3)
                         if float(n.get("created") or 0) >= started - 600]
            except ValueError as fault:
                self.log.debug("заметки GameSmith: %s", fault)
            save_session(home, {"name": row["name"], "via": "gamesmith", "started": started,
                                "ended": started + int(row["duration_seconds"]), "notes": notes})

    def game_to_talk(self) -> dict | None:
        from .gameguard import pending_talk
        return pending_talk(Path(self._require_context().cfg.paths.home)) if self.enabled else None

    def games_digest(self) -> str:
        from .gameguard import games_digest
        return games_digest(Path(self._require_context().cfg.paths.home), locale=profile_locale(self._require_context().cfg)) if self.enabled else ""

    def game_line(self, row: dict) -> str:
        from .gameguard import talk_line
        return talk_line(row)

    def game_talked(self, row: dict) -> None:
        from .gameguard import mark_talked
        mark_talked(Path(self._require_context().cfg.paths.home), row)

    @hook("prompt.build", priority=54)
    def recent_game(self, ev) -> None:

        if not self.enabled or ev.get("warm") or is_game_session(str(ev.get("session") or "")) \
                or str(ev.get("role") or "admin") != "admin":
            return
        from .gameguard import mark_talked, pending_talk, talk_line
        home = Path(self._require_context().cfg.paths.home)
        row = pending_talk(home)
        if row is None:
            return
        ev.data.setdefault("tail", []).append(talk_line(row))
        mark_talked(home, row)

    def _steam_loop(self) -> None:
        from .gamesmith import steam_refresh

        while not self._steam_stop.is_set():
            force = self._steam_wake.is_set()
            self._steam_wake.clear()
            try:
                steam_refresh(force)
            except ValueError as fault:
                self.log.debug("GameSmith Steam: %s", fault)
            self._steam_wake.wait(90)

    @tool("Inspect GameSmith library, history, status, recommendations, profiles, mods or plugins. "
          "Use query for a game. Steam actions include steam_library, steam_installed, "
          "steam_deals, steam_free, steam_verify, steam_news and steam_alerts. Verify an App ID "
          "before claiming a deal. Launch only on request.",
          side_effects=True)
    def gamesmith(self, action: str = "library", query: str = "", limit: int = 12, minutes: int = 0) -> str:
        from ely.core.scope import current_role

        from . import gamesmith
        if not self.enabled or current_role() != "admin":
            raise ValueError("GameSmith доступен только хозяину")
        action = action.strip().lower()
        from ely.workstation import game_bridge
        bridge = game_bridge(getattr(self, "app", None))
        port = (getattr(self._require_context().cfg, "webui", None) or {}).get("port", 0)
        if action == "open":
            return gamesmith.open_launcher(query, self._require_context().cfg.paths.home, int(port), **({"bridge": bridge} if bridge else {}))
        if action == "play":
            return gamesmith.play(query, self._require_context().cfg.paths.home, int(port), **({"bridge": bridge} if bridge else {}))
        if action == "suggest":
            return gamesmith.suggest_report(query, minutes, limit)
        if action == "inspect":
            return gamesmith.workshop_inspect(query)
        if action == "mod_guide":
            return gamesmith.mod_guide(query)
        if action == "unity_fields":
            return gamesmith.unity_code(query, "", "")
        if action == "mods":
            return gamesmith.mods_report(query)
        if action == "plugins":
            return gamesmith.plugins_report(query)
        if action == "steam_verify":
            offer = gamesmith.steam_verify(query.strip())
            return "\n".join(offer[key] for key in ("name", "message", "url") if offer.get(key))
        if action.startswith("steam_"):
            return gamesmith.steam_report(action.removeprefix("steam_"), query, max(1, min(30, limit)))
        if action not in ("library", "history", "status", "recommend", "progress"):
            raise ValueError("GameSmith: library, history, status, recommend, suggest, progress, mods, plugins, play или open")
        return gamesmith.report(action, query, max(1, min(30, limit)))

    @tool("Configure a GameSmith action for a supported local game after inspecting its options. "
          "Supply the game's exact label, target and value.",
          side_effects=True)
    def gamesmith_action(self, game: str, label: str, kind: str, target: int = 0, value: int = 0) -> str:
        from ely.core.scope import current_role

        from . import gamesmith
        if not self.enabled or current_role() != "admin":
            raise ValueError("GameSmith доступен только хозяину")
        return gamesmith.workshop_add(game, label, kind, target, value)

    @tool("Find a class or matching code in the selected local Unity project.")
    def gamesmith_unity_code(self, game: str, find: str = "", cls: str = "") -> str:
        from ely.core.scope import current_role

        from . import gamesmith
        if not self.enabled or current_role() != "admin":
            raise ValueError("GameSmith доступен только хозяину")
        return gamesmith.unity_code(game, find, cls)

    @tool("Configure a supported local Unity game option using the specified class, field and "
          "label.",
          side_effects=True)
    def gamesmith_unity_cheat(self, game: str, cls: str, field: str, label: str,
                              kind: str = "set", value: float = 0, reach: str = "") -> str:
        from ely.core.scope import current_role

        from . import gamesmith
        if not self.enabled or current_role() != "admin":
            raise ValueError("GameSmith доступен только хозяину")
        got = gamesmith.unity_cheat_add(game, cls, field, label, kind, value, reach)
        where = f"клавиша {got['key']}" if got.get("key") else "меню F10"

        swap = f" Заменил прежний: {', '.join('«' + str(x) + '»' for x in got['replaced'])}." if got.get("replaced") else ""
        return f"Пункт «{got.get('label')}» ({got.get('kind')} {got.get('value')}), {where}.{swap}"

    @tool("Manage entries in the selected game's local Unity menu.",
          side_effects=True)
    def gamesmith_unity_menu(self, game: str, action: str, label: str = "") -> str:
        from ely.core.scope import current_role

        from . import gamesmith
        if not self.enabled or current_role() != "admin":
            raise ValueError("GameSmith доступен только хозяину")
        if action not in ("remove", "install"):
            raise ValueError("action: remove или install")
        got = gamesmith.game_act("cheat_" + action, game, label)
        keys = "Ctrl+1…Ctrl+0, в консоли «gs»" if got.get("backend") == "ue4ss" else "F10"
        return (f"Плагин меню: {got['plugin']}. Пунктов: {len(got['cheats'])}. "
                + (f"В игре — {keys}." if action == "install" else ""))

    @tool("Prepare a named GameSmith mod from the supplied source for a local game.",
          side_effects=True)
    def gamesmith_mod(self, game: str, name: str, code: str) -> str:
        from ely.core.scope import current_role

        from . import gamesmith
        if not self.enabled or current_role() != "admin":
            raise ValueError("GameSmith доступен только хозяину")
        return gamesmith.workshop_script(game, name, code)

    @tool("Read a project file for the selected game.")
    def gamesmith_game_file(self, game: str, path: str) -> str:
        from ely.core.scope import current_role

        from . import gamesmith
        if not self.enabled or current_role() != "admin":
            raise ValueError("GameSmith доступен только хозяину")
        return gamesmith.game_file(game, path)

    @tool("Save a draft mod file for inspection before activation.",
          side_effects=True)
    def gamesmith_mod_draft(self, game: str, name: str, filename: str, code: str) -> str:
        from ely.core.scope import current_role

        from . import gamesmith
        if not self.enabled or current_role() != "admin":
            raise ValueError("GameSmith доступен только хозяину")
        return gamesmith.mod_draft(game, name, filename, code)

    @tool("Set the order of the supplied mod IDs for the selected game.",
          side_effects=True)
    def gamesmith_mod_order(self, game: str, ids: str) -> str:
        from ely.core.scope import current_role

        from . import gamesmith
        if not self.enabled or current_role() != "admin":
            raise ValueError("GameSmith доступен только хозяину")
        return gamesmith.mods_reorder(game, ids)

    @tool("Record a plugin load-order rule. Place plugin after the named dependency and explain "
          "the reason.",
          side_effects=True)
    def gamesmith_plugin_rule(self, game: str, plugin: str, after: str, reason: str) -> str:
        from ely.core.scope import current_role

        from . import gamesmith
        if not self.enabled or current_role() != "admin":
            raise ValueError("GameSmith доступен только хозяину")
        return gamesmith.plugin_rule(game, plugin, after, reason)

    @tool("Sort game plugins using recorded dependencies and review conflicts.",
          side_effects=True)
    def gamesmith_plugin_sort(self, game: str) -> str:
        from ely.core.scope import current_role

        from . import gamesmith
        if not self.enabled or current_role() != "admin":
            raise ValueError("GameSmith доступен только хозяину")
        return gamesmith.plugin_sort(game)

    def game_panel(self, view: str, query: str) -> dict:
        from ely.core.scope import current_role

        from . import gamesmith
        if not self.enabled or current_role() != "admin":
            raise ValueError("GameSmith доступен только хозяину")
        if view == "cards":
            return {"cards": gamesmith.hub_cards(query)}
        if view == "detail":
            return gamesmith.game_detail(query)
        if view == "cheats":
            return gamesmith.unity_cheats(query)
        if view == "settings":
            return gamesmith.game_settings(query)
        if view == "system":
            return gamesmith.system_rows(force=query == "force")
        if view == "proton":
            return gamesmith.proton_rows(force=query == "force")
        if view == "proton_alerts":
            return gamesmith.proton_alerts()
        if view.startswith("steam_"):
            return gamesmith.steam_view(view.removeprefix("steam_"), query, 60)

        if view.startswith("suggest"):
            minutes = view.removeprefix("suggest")
            return {"rows": gamesmith.suggest_rows(query, int(minutes) if minutes.isdigit() else 0, 30)}
        return {"rows": gamesmith.public_rows(view, query, 60)}

    def game_control(self, op: str, root: str, arg: str) -> dict:
        from ely.core.scope import current_role

        from . import gamesmith
        if not self.enabled or current_role() != "admin":
            raise ValueError("GameSmith доступен только хозяину")
        if op == "play":
            want = json.loads(arg or "{}")
            return self.game_play(root, want.get("allow_download") is True, str(want.get("steam") or "ask"))
        return gamesmith.game_act(op, root, arg)

    def game_play(self, query: str, allow_download: bool, steam: str) -> dict:

        from ely.core.scope import current_role

        from . import gamesmith
        if not self.enabled or current_role() != "admin":
            raise ValueError("GameSmith доступен только хозяину")
        from ely.workstation import game_bridge
        bridge = game_bridge(getattr(self, "app", None))
        port = (getattr(self._require_context().cfg, "webui", None) or {}).get("port", 0)
        return gamesmith.play_game(query, self._require_context().cfg.paths.home, int(port),
                                   allow_download=allow_download, steam=steam, **({"bridge": bridge} if bridge else {}))

    def steam_control(self, action: str, appid: str) -> str | dict:
        from ely.core.scope import current_role

        from . import gamesmith
        if not self.enabled or current_role() != "admin":
            raise ValueError("GameSmith доступен только хозяину")
        if action == "verify":
            return gamesmith.steam_verify(appid)
        if action == "refresh":
            self._steam_wake.set()
            return "Синхронизация Steam запущена."
        result = gamesmith.steam_action(action, appid)
        if action in ("follow", "unfollow"):
            self._steam_wake.set()
        return result

    @hook("turn.start", priority=6)
    def intercept(self, ev) -> None:

        if not self.enabled or is_game_session(str(ev.get("session") or "")) \
                or str(ev.get("role") or "admin") != "admin":
            return
        text = str(ev.get("text") or "")
        if sense := sense_of(text):
            reply = self.sense(sense, str(ev.get("scope") or "default"))
            if reply:
                ev.cancel("desktop:sense")
                ev.data["reply"] = reply
                return
        if act := touch_of(text):
            kind, target = act
            reply = (self.screen_click(target="", confirm=True) if kind == "confirm"
                     else self.screen_click(target=target))
            if reply:
                ev.cancel("desktop:touch")
                ev.data["reply"] = reply
                return
        if mentions_clipboard(text):

            try:
                clip = self.senses.clipboard()
            except (OSError, RuntimeError, ValueError) as fault:
                self.log.warning("desktop: буфер не прочитался: %s", fault)
                clip = ""
            if clip.strip():
                cut = "" if len(clip) <= CLIP_MAX else f" (первые {CLIP_MAX} знаков из {len(clip)})"
                ev.data["text"] = f"{text}\n\n[Буфер обмена сейчас{cut}: «{clip[:CLIP_MAX]}»]"
            return
        intent = parse(text)
        if intent is None:
            return
        reply = self.do(intent)
        if reply is None:
            return
        ev.cancel("desktop:handled")
        ev.data["reply"] = reply

    def sense(self, kind: str, scope: str = "default") -> str | None:
        try:
            if kind == "pc":
                return pc_words(self.senses.pc())
            if kind == "brief":
                return self.brief(scope)
            if kind == "playing":
                now = self.senses.playing(self.hands.player())
                return f"Играет: {now}." if now else "Сейчас ничего не играет."
        except (OSError, RuntimeError, ValueError) as fault:
            self.log.warning("desktop: %s не вышло: %s", kind, fault)
        return None

    def _plug(self, name: str):
        reg = getattr(self.app, "registry", None)
        entry = getattr(reg, "plugins", {}).get(name) if reg is not None else None
        return getattr(entry, "instance", None) if entry else None

    def brief(self, scope: str) -> str:

        import time as _time
        parts: dict[str, str] = {"pc": pc_words(self.senses.pc())}
        daily, pulse, models = self._plug("daily"), self._plug("pulse"), \
            getattr(getattr(self.app, "registry", None), "services", {}).get("models") if self.app else None
        try:
            parts["today"] = daily.today(scope) if daily is not None else ""
            note = pulse.latest() if pulse is not None else None
            parts["pulse"] = str(note["intent"]) if note else ""
            parts["model"] = str(getattr(models, "current", "") or "") if models is not None else ""
        except Exception as fault:                       # noqa: BLE001 - Keep the rest of the report when a section is unavailable
            self.log.warning("desktop: кусок сводки не собрался: %s", fault)
        return brief_words(_time.time(), parts["pc"], parts.get("today", ""), parts.get("pulse", ""),
                           parts.get("model", ""))

    def _vision(self) -> bool:
        """Determine whether the active model has a vision projector."""
        models = getattr(getattr(self.app, "registry", None), "services", {}).get("models") \
            if self.app is not None else None
        prof = getattr(models, "profiles", {}).get(getattr(models, "current", "")) if models else None
        mmproj = getattr(prof, "mmproj", "") if prof else ""
        return bool(mmproj) and Path(str(mmproj)).expanduser().exists()

    def do(self, intent: Intent) -> str | None:
        """Perform a recognized action or return None for the model to handle it."""
        hands = self.hands
        try:
            if intent.kind == "open":
                url = hands.site(intent.arg)
                if url:
                    hands.open_url(url)
                    return f"Открываю {intent.arg}."
                app = hands.find_app(intent.arg)
                if app is None:
                    return None
                hands.launch(app[0])
                return f"Запускаю {app[1]}."
            if intent.kind == "youtube":
                url, title = hands.youtube_video(intent.arg)
                hands.open_url(url)
                return f"Включаю: {title}." if title else "Включаю на YouTube."
            if intent.kind == "youtube_search":
                hands.youtube_search(intent.arg)
                return f"Ищу на YouTube: {intent.arg}."
            if intent.kind == "media":
                hands.media(intent.arg)
                return {"пауза": "Пауза.", "играй": "Продолжаю.",
                        "следующее": "Следующее.", "предыдущее": "Предыдущее."
                        }.get(intent.arg, "Готово.")
            if intent.kind == "volume":
                level = hands.set_volume(intent.arg)
                if intent.arg == "mute":
                    return "Звук выключила."
                return f"Громкость {level}%." if level >= 0 else "Готово."
        except LookupError as miss:
            if intent.kind == "media":
                return None
            return f"Не вышло: {miss}."
        except (OSError, RuntimeError, ValueError) as fault:
            self.log.warning("desktop: %s «%s» сорвалось: %s", intent.kind, intent.arg, fault)
            return f"Не получилось ({intent.kind}): {fault}"
        return None

    @tool("Open a selected application, file or URL on the desktop.",
          {"type": "object", "properties": {
              "target": {"type": "string", "description": "что открыть"}},
           "required": ["target"]}, risk=Risk.SAFE)
    def desktop_open(self, target: str) -> str:
        said = self.do(Intent("open", target))
        return said or f"Не нашла ни сайта, ни программы «{target}»."

    @tool("Search YouTube or play the selected result. Set search_only when the user wants "
          "suggestions.",
          {"type": "object", "properties": {
              "query": {"type": "string"},
              "search_only": {"type": "boolean", "default": False}},
           "required": ["query"]}, risk=Risk.SAFE)
    def youtube_play(self, query: str, search_only: bool = False) -> str:
        return self.do(Intent("youtube_search" if search_only else "youtube", query)) or "Не вышло."

    @tool("Control the active media player using the requested action.",
          {"type": "object", "properties": {
              "action": {"type": "string",
                         "enum": ["пауза", "играй", "следующее", "предыдущее"]}},
           "required": ["action"]}, risk=Risk.SAFE)
    def media_control(self, action: str) -> str:
        return self.do(Intent("media", action)) or "Не вышло."

    @tool("Set the system volume to the requested level.",
          {"type": "object", "properties": {"level": {"type": "string"}},
           "required": ["level"]}, risk=Risk.SAFE)
    def set_volume(self, level: str) -> str:
        return self.do(Intent("volume", level)) or "Не вышло."

    @tool("Inspect the selected window or screen to answer a question. Avoid unrelated private "
          "content.",
          {"type": "object", "properties": {
              "question": {"type": "string"}, "window": {"type": "boolean", "default": False}}},
          risk=Risk.SAFE)
    def screen_look(self, question: str = "", window: bool = False) -> str:
        try:
            shot = self.senses.screenshot(window=window)
        except (OSError, RuntimeError, subprocess.SubprocessError) as fault:
            return f"Снимок экрана не получился: {fault}"

        try:
            if self._vision():
                seen = self._look(shot, question)
                if seen:
                    return f"На экране (смотрела сама): {seen}"
            try:
                text = self.senses.ocr(shot)
            except (OSError, RuntimeError, subprocess.SubprocessError) as fault:
                return f"Экран сняла, но текст не распознался: {fault}"
        finally:
            shot.unlink(missing_ok=True)
        if not text:
            return "Экран сняла, но текста на нём не нашла, а зрения у поднятой модели нет."
        return ("Зрения у поднятой модели нет — вот текст с экрана (распознан, возможны "
                f"опечатки; картинки и цвета не видны):\n{text}")

    def _look(self, shot: Path, question: str) -> str:
        """Ask about one screenshot without adding it to chat history."""
        try:
            jpeg = subprocess.run(["magick", str(shot), "-resize", "1600x1600>", "-quality", "85", "jpeg:-"],
                                  capture_output=True, timeout=30, check=True).stdout
            part = {"type": "image_url", "image_url": {
                "url": "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")}}
            ask = question.strip() or "Briefly describe the visible windows, contents and activity."
            reply = self.app.llm.chat([{"role": "user", "content": [
                {"type": "text", "text": ask + f" Answer in {response_language(self._require_context().cfg)}. "
                 "Use 3 to 6 sentences and describe only what is visible."},
                part]}], preset="exact", max_tokens=500)
            return " ".join(str(reply.content or "").split())
        except Exception as fault:                       # noqa: BLE001 - Text remains available without vision
            self.log.warning("desktop: модель не посмотрела на экран: %s", fault)
            return ""

    def _point_by_vision(self, shot: Path, label: str) -> tuple[int, int] | None:
        """Return the button center in image pixels, or None if unclear."""
        if not self._vision() or not label.strip():
            return None
        ask = (f"Locate the button or label {json.dumps(label.strip(), ensure_ascii=False)}. "
               'Return its center in screenshot pixels as JSON only, e.g. {"x":123,"y":456}. '
               'If missing, return {"x":-1,"y":-1}.')
        try:
            jpeg = subprocess.run(
                ["magick", str(shot), "-resize", "1600x1600>", "-quality", "85",
                 "jpeg:-"],
                capture_output=True, timeout=30, check=True).stdout
            part = {"type": "image_url", "image_url": {
                "url": "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")}}
            reply = self.app.llm.chat(
                [{"role": "user", "content": [
                    {"type": "text", "text": ask}, part]}],
                preset="exact", max_tokens=80)
            raw = str(getattr(reply, "content", "") or "")
            m = re.search(r"\{[^{}]*\}", raw)
            if not m:
                return None
            data = json.loads(m.group(0))
            x, y = int(data["x"]), int(data["y"])
            if x < 0 or y < 0:
                return None
            return x, y
        except Exception as fault:                       # noqa: BLE001
            self.log.warning("desktop: координаты с глаз не вышли: %s", fault)
            return None

    def _scale_point(self, shot: Path, x: int, y: int) -> tuple[int, int]:
        """Map screenshot pixels to screen coordinates after Spectacle scaling."""
        try:
            from PIL import Image
            w, h = Image.open(shot).size
        except Exception as fault:                                # noqa: BLE001
            _log.warning("plugin._scale_point: %s", fault)
            return x, y
        if w <= 0 or h <= 0:
            return x, y

        try:
            out = subprocess.run(
                ["kscreen-doctor", "-o"], capture_output=True, text=True,
                timeout=4, check=False).stdout
            m = re.search(r"Geometry:\s*\d+,\d+\s+(\d+)x(\d+)", out)
            if not m:
                return x, y
            sw, sh = int(m.group(1)), int(m.group(2))
            if sw == w and sh == h:
                return x, y
            return int(x * sw / w), int(y * sh / h)
        except Exception as fault:                                # noqa: BLE001
            _log.warning("plugin._scale_point: %s", fault)
            return x, y

    def _find_point(self, shot: Path, labels: list[str]) -> tuple[int, int, str] | None:

        clean = [x.strip() for x in labels if x and x.strip()]
        for label in clean:
            at = self.senses.locate(shot, label)
            if at:
                return at[0], at[1], label
        if clean:
            guess = clean[0] if len(clean) == 1 else "подтверждение / Accept / Allow"
            at = self._point_by_vision(shot, guess)
            if at:
                return at[0], at[1], guess
        return None

    @tool("Click a visible target or coordinates in the selected window. Verify the target first "
          "and require user confirmation for consequential actions.",
          {"type": "object", "properties": {
              "target": {"type": "string",
                         "description": "подпись кнопки: Подтвердить, Accept…"},
              "x": {"type": "integer", "default": 0},
              "y": {"type": "integer", "default": 0},
              "confirm": {"type": "boolean", "default": False},
              "window": {"type": "boolean", "default": False}}},

          risk=Risk.SAFE, side_effects=True)
    def screen_click(self, target: str = "", x: int = 0, y: int = 0,
                     confirm: bool = False, window: bool = False) -> str:
        try:
            shot = self.senses.screenshot(window=window)
        except (OSError, RuntimeError, subprocess.SubprocessError) as fault:
            return f"Снимок для клика не вышел: {fault}"
        try:
            point = None
            found = ""
            if x > 0 and y > 0 and not target and not confirm:
                point = (x, y)
                found = f"координаты {x},{y}"
            else:
                labels: list[str] = []
                if target.strip():
                    labels.append(target.strip())
                if confirm or not labels:
                    labels.extend(ACCEPT_LABELS)
                hit = self._find_point(shot, labels)
                if hit is None:
                    preview = ""
                    try:
                        preview = self.senses.ocr(shot)[:400]
                    except Exception as oops:                     # noqa: BLE001
                        _log.warning("plugin.screen_click: %s", oops)
                        pass
                    hint = f" На экране видно: {preview}" if preview else ""
                    return ("Не нашла кнопку"
                            + (f" «{target}»" if target else " подтверждения")
                            + " на экране." + hint)
                px, py, found = hit
                point = self._scale_point(shot, px, py)
            assert point is not None
            try:
                self.touch.click(point[0], point[1])
            except (OSError, RuntimeError, ValueError) as fault:
                return f"Кнопка «{found}» нашлась в ({point[0]},{point[1]}), " \
                       f"но клик не вышел: {fault}"
            return f"Нажала «{found}» в ({point[0]},{point[1]})."
        finally:
            shot.unlink(missing_ok=True)

    @tool("Type the supplied text into the focused field after checking the destination.",
          {"type": "object", "properties": {"text": {"type": "string"}},
           "required": ["text"]},
          risk=Risk.SAFE, side_effects=True)
    def screen_type(self, text: str) -> str:
        try:
            return "Готово: " + self.touch.type_text(text)
        except (OSError, RuntimeError, ValueError) as fault:
            return f"Набрать не вышло: {fault}"

    @tool("Send a key or shortcut to the focused window.",
          {"type": "object", "properties": {
              "keys": {"type": "string",
                       "description": "Return | Tab | Esc | ctrl+s | alt+a"}},
           "required": ["keys"]},
          risk=Risk.SAFE, side_effects=True)
    def screen_key(self, keys: str) -> str:
        try:
            return "Готово: " + self.touch.key(keys)
        except (OSError, RuntimeError, ValueError) as fault:
            return f"Клавиша не нажалась: {fault}"

    @tool("Read the current clipboard when the task requires it.", risk=Risk.SAFE)
    def clipboard_read(self) -> str:
        try:
            clip = self.senses.clipboard()
        except (OSError, RuntimeError) as fault:
            return f"Буфер не прочитался: {fault}"
        return f"В буфере ({len(clip)} знаков):\n{clip[:CLIP_MAX]}" if clip.strip() else "Буфер пуст."

    @tool("Replace clipboard contents with the supplied text.",
          {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
          risk=Risk.SAFE)
    def clipboard_write(self, text: str) -> str:
        try:
            self.senses.set_clipboard(text)
        except (OSError, RuntimeError) as fault:
            return f"В буфер не положилось: {fault}"
        return f"Положила в буфер ({len(text)} знаков)."

    @tool("Report desktop and computer status.", risk=Risk.SAFE)
    def pc_status(self) -> str:
        try:
            return pc_words(self.senses.pc())
        except (OSError, RuntimeError, ValueError) as fault:
            return f"Сводка не собралась: {fault}"
