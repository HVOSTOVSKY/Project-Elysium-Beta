"""Handle Telegram Mini App authentication, views and actions."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from ely import hardware
from ely.core import quiet

from .telegram_creative import TelegramCreative
from .telegram_game import TelegramGame
from .telegram_memory import KINDS, TelegramMemory
from .telegram_more import TelegramMore
from .telegram_music import TelegramMusic
from .telegram_studio import TelegramStudio
from .telegram_webapp import InitDataError, trim_guest, verify_init_data

_log = logging.getLogger("ely.local_web")

def _queue_size(channel) -> int:

    jobs = getattr(channel, "jobs", None)
    try:
        return jobs.qsize() if jobs is not None else 0
    except Exception as fault:
        quiet.warn(_log, "plugin._queue_size: %s", fault)
        return 0

class TelegramMixin(TelegramMore, TelegramGame, TelegramStudio, TelegramMusic, TelegramCreative):
    """Extend LocalWebPlugin with Telegram Mini App endpoints."""

    app: Any
    ctx: Any
    log: Any

    _owner_chat: Any
    plugin_of: Any
    _tg_queue: Any
    today: Any

    def telegram_auth(self, raw: str) -> dict:
        data = verify_init_data(raw, str(self.ctx.cfg.telegram.token or ""))
        telegram: Any = self.app.registry.channels.get("telegram")
        if telegram is None:
            raise InitDataError("Telegram-канал не загружен")
        chat_id = int(data["user"]["id"])
        if not telegram._allowed(chat_id):
            raise InitDataError("доступ к Элизе не разрешён")
        data["role"] = telegram.role_of(chat_id)
        data["owner"] = str(chat_id) == str((telegram.tg.admin_chats or [""])[0])
        return data

    def telegram_state(self, auth: dict) -> dict:
        user, role = auth["user"], auth["role"]
        chat_id, scope = int(user["id"]), f"telegram:{int(user['id'])}"
        admin = bool(auth.get("owner"))
        model = self.app.registry.services.get("models")
        telegram: Any = self.app.registry.channels.get("telegram")
        alive = bool(model and model.alive())
        profile = str(getattr(model, "current", "") or "")
        profiles = [{"name": name, "detail": "текущий" if name == profile else "доступен"}
                    for name in getattr(model, "profiles", {})]

        memory = TelegramMemory(self.app, auth)

        skill_plugin = getattr(self.app.registry.plugins.get("skills"), "instance", None)
        library = skill_plugin if admin else getattr(skill_plugin, "stock", None)
        catalog = library.all() if library else []
        skills = [{"name": item.name, "stage": item.stage,
                   "detail": item.description,
                   **({"id": item.name, "actions": [["skill_promote", "Одобрить"],
                                                       ["skill_drop", "Удалить"]]}
                      if admin and item.stage == "draft" else {})}
                  for item in catalog
                  if admin or item.stage != "draft"]

        scheduler = self.app.registry.services.get("scheduler")
        tasks = []
        for task in getattr(scheduler, "tasks", {}).values():
            if admin or str(task.chat_id) == str(chat_id):
                tasks.append({"id": task.id, "title": task.id,
                              "schedule": task.schedule,
                              "detail": f"{task.kind} · {task.last_status or 'ещё не запускалась'}",
                              "actions": [["task_remove", "Удалить"]]})
        reminder_scopes = sorted(memory.scopes)
        reminders = []
        for item_scope in reminder_scopes:
            for item in self.app.store.daily_items(item_scope, limit=100):
                reminders.append({"id": item["id"], "text": item["text"],
                                  "detail": item_scope,
                                  "actions": [["reminder_cancel", "Отменить"]]})

        sessions = self.app.store.recent_sessions(limit=100, scope=None if admin else scope)
        journal = [{"id": item["id"], "title": item.get("title") or item["id"],
                    "detail": item.get("source") or "Telegram"} for item in sessions]
        router = getattr(self.app.registry.plugins.get("router"), "instance", None)
        settings = [
            {"name": "Роль", "detail": role},
            {"name": "Маршрутизация", "detail": str(getattr(router, "mode", "—"))},
            {"name": "Длина ответов", "detail": str(
                self.app.store.user_setting("global", "verbosity", "обычно"))},
        ]
        return trim_guest(auth, {"user": user, "role": role,
                "system": {"ok": alive, "model": "модель на связи" if alive else
                           "модель недоступна", "profile": profile or "offline",
                           "queue": _queue_size(telegram),
                           "sessions": len(telegram.agents) if telegram else 0,
                           "summary": ("система готова" if alive else
                                       "система работает без модели")},
                "profiles": profiles, "memory": memory.cards(),
                "skills": skills, "tasks": tasks, "reminders": reminders,
                "journal": journal, "settings": settings})

    def telegram_action(self, auth: dict, data: dict) -> dict:
        chat_id = int(auth["user"]["id"])
        scope = f"telegram:{chat_id}"
        action = str(data.get("action") or "")
        raw_id = str(data.get("id") or "")
        admin = bool(auth.get("owner"))
        if action in KINDS:
            return TelegramMemory(self.app, auth).decide(data)
        if action in {"skill_promote", "skill_drop"}:
            if not admin:
                raise ValueError("действие доступно только администратору")
            skill = getattr(self.app.registry.plugins.get("skills"), "instance", None)
            if skill is None:
                raise ValueError("Модуль навыков недоступен")
            result = (skill.promote(str(raw_id), "tested") if action == "skill_promote"
                      else skill.drop(str(raw_id)))
        elif action == "task_remove":
            scheduler = self.app.registry.services.get("scheduler")
            task = getattr(scheduler, "tasks", {}).get(str(raw_id))
            if scheduler is None or task is None or (
                    not admin and str(task.chat_id) != str(chat_id)):
                raise ValueError("нет своей такой задачи")
            result = scheduler.schedule_remove(str(raw_id))
        elif action == "reminder_cancel":
            item_id = int(raw_id)
            own = {item["id"] for item in self.app.store.daily_items(scope, limit=500)}
            if not admin and item_id not in own:
                raise ValueError("нельзя отменить чужое напоминание")
            self.app.store.daily_mark(item_id, "cancelled")
            result = "напоминание отменено"
        else:
            raise ValueError("неизвестное действие")
        return {"result": result}

    def _imagine(self) -> Any:
        entry = self.app.registry.plugins.get("imagegen")
        plug = getattr(entry, "instance", None) if entry else None
        if plug is None or not hasattr(plug, "imagine_api"):
            raise ValueError("плагин картинок не загружен")
        return plug

    def _imagine_call(self, data: dict) -> dict:
        got = self._imagine().imagine_api(data)
        if isinstance(got, dict) and got.get("error"):
            raise ValueError(str(got["error"]))
        return got

    def _picture(self, raw: str) -> Path:

        plug = self._imagine()
        dirs = [d.resolve() for d in (plug._out(), plug._comfy_out()) if d is not None and d.is_dir()]
        path = Path(raw).resolve()
        if path.parent not in dirs or path.suffix.lower() not in PICTURES or not path.is_file():
            raise ValueError("картинка не из галереи")
        return path

    def _preview(self, path: Path, size: int) -> str:
        """Cache JPEG preview data URLs by file path, modification time and size."""
        import base64
        import hashlib

        from PIL import Image, ImageOps

        cache = Path(self.ctx.home) / "imagegen" / "mini-previews"
        cache.mkdir(parents=True, exist_ok=True)
        key = hashlib.sha1(f"{path}|{path.stat().st_mtime_ns}|{size}".encode()).hexdigest()[:24]
        dest = cache / f"{key}.jpg"
        if not dest.is_file():
            with Image.open(path) as src:
                img = ImageOps.exif_transpose(src).convert("RGB")
                img.thumbnail((size, size))
                img.save(dest, "JPEG", quality=84, optimize=True)
        return "data:image/jpeg;base64," + base64.b64encode(dest.read_bytes()).decode()

    def telegram_work(self, auth: dict, data: dict) -> dict:
        owner = self._owner_chat()[1]
        if (not owner or auth.get("role") != "admin"
                or str((auth.get("user") or {}).get("id")) != str(owner)):
            raise PermissionError("Owner required")
        return self.plugin_of("goals").control_work(owner, data)

    def telegram_home(self, auth: dict, _data: dict) -> dict:
        """Build the Mini App home page from desktop data filtered by user permissions."""
        owner, admin = bool(auth.get("owner")), auth.get("role") == "admin"
        model = self.app.registry.services.get("models")
        telegram: Any = self.app.registry.channels.get("telegram")
        alive = bool(model and model.alive())
        out: dict = {"name": str(auth["user"].get("first_name") or ""), "role": auth["role"],
                     "owner": owner, "eliza": {"alive": alive}}
        if admin:
            out["eliza"].update(profile=str(getattr(model, "current", "") or ""),
                                queue=_queue_size(telegram))
        loaded = self.app.registry.plugins
        out["features"] = [
            feature for feature, module, handler in (
                ("game", "gm", "telegram_g_parties"), ("music", "music", "telegram_music"),
                ("imagine", "imagegen", "telegram_gallery"), ("voice", "tts", "telegram_voice"))
            if getattr(loaded.get(module), "instance", None) is not None
            and callable(getattr(self, handler, None)) and (owner or feature != "voice")
        ]
        parties = self.telegram_g_parties(auth, {})["parties"] if "game" in out["features"] else []
        if parties:
            out["party"] = parties[0]
        if owner:
            entry = getattr(self.app.registry, "plugins", {}).get("goals")
            work = getattr(getattr(entry, "instance", None), "work", None)
            if work is not None:
                out["work"] = work.owner_cards(int(auth["user"]["id"]))
            today = self.today()
            out["today"] = {k: today.get(k) for k in ("turns", "sessions", "waiting", "drawn")}
            if vram := hardware.panel_vram(model):
                out["vram"] = {"used_mb": vram[0], "total_mb": vram[1]}
            if "imagine" not in out["features"]:
                return out
            try:
                got = self._imagine_call({"action": "gallery", "limit": 6})
                out["pictures"] = [{"path": i["path"], "prompt": i["prompt"][:120]} for i in got["images"]]
            except (ValueError, KeyError) as error:
                quiet.warn(_log, "мини-апп: галерея на Доме: %s", error)
        return out

    def telegram_gallery(self, _auth: dict, data: dict) -> dict:
        got = self._imagine_call({"action": "gallery", "offset": int(data.get("offset") or 0),
                                  "limit": min(int(data.get("limit") or 24), 60)})
        return {"total": got.get("total", 0),
                "images": [{k: i.get(k) for k in ("path", "at", "model", "prompt", "seed", "by")}
                           for i in got.get("images", [])]}

    def telegram_thumb(self, auth: dict, data: dict) -> dict:
        return {"src": self._preview(self._own_picture(auth, str(data.get("path") or "")), 360)}

    def telegram_image(self, auth: dict, data: dict) -> dict:
        path = self._own_picture(auth, str(data.get("path") or ""))
        card: dict = {}
        try:
            card = self._imagine_call({"action": "passport", "path": str(path)}).get("passport") or {}
        except ValueError as error:
            quiet.warn(_log, "мини-апп: паспорт картинки: %s", error)
        req = card.get("request") or {}
        return {"src": self._preview(path, 1280), "path": str(path),
                "prompt": req.get("prompt") or "", "negative": req.get("negative") or "",
                "model": Path(str(req.get("model_path") or "")).stem, "seed": req.get("seed"),
                "size": [req.get("width"), req.get("height")], "steps": req.get("steps"),

                "loras": [[Path(str(x[0])).stem, x[1]] for x in req.get("loras") or []
                          if isinstance(x, (list, tuple)) and len(x) == 2]}

    def telegram_job(self, _auth: dict, data: dict) -> dict:
        got = self._imagine_call({"action": "job", "job": str(data.get("job") or "")})
        return {k: got.get(k) for k in ("state", "text", "path", "seconds")}

    def telegram_model(self, _auth: dict, data: dict) -> dict:
        models = self.app.registry.services.get("models")
        if models is None:
            raise ValueError("службы моделей нет")
        op = str(data.get("op") or "")
        if op == "start":
            return {"result": models.model_start(str(data.get("profile") or ""))}
        if op == "stop":
            return {"result": models.model_stop()}
        raise ValueError(f"не знаю «{op}»")

    def telegram_call(self, method: str, name: str, auth: dict, data: dict) -> tuple[int, dict]:
        """Dispatch Mini App requests by ROUTES permissions and return status and response."""
        route = ROUTES.get((method, name))
        if route is None:
            return 404, {"error": "нет такого пути"}
        who, handler = route
        if who == "owner" and not auth.get("owner"):
            return 403, {"error": "это доступно только хозяину"}
        fn = getattr(self, handler, None)
        if not callable(fn):
            return 404, {"error": "нет такого пути"}
        try:
            return 200, fn(auth, data)
        except PermissionError as error:
            return 403, {"error": str(error)}
        except (ValueError, KeyError) as error:
            return 400, {"error": str(error)}

    def telegram_state_r(self, auth: dict, _data: dict) -> dict:
        return self.telegram_state(auth)

    def telegram_game_r(self, auth: dict, data: dict) -> dict:
        if "receipt" in data:
            return self.telegram_g_state(auth, data)
        if "before" in data:
            return self._play(auth, self.game_journal, data.get("party"), data["before"], data.get("revision"))
        return self.telegram_game(auth, str(data.get("party") or ""), data.get("hero", ""))

PICTURES = (".png", ".jpg", ".jpeg", ".webp")

ROUTES: dict[tuple[str, str], tuple[str, str]] = {
    ("GET", "state"): ("all", "telegram_state_r"),
    ("GET", "game"): ("all", "telegram_game_r"),
    ("GET", "home"): ("all", "telegram_home"),
    ("POST", "action"): ("all", "telegram_action"),
    ("POST", "game_action"): ("all", "telegram_game_action"),
    ("GET", "gallery"): ("owner", "telegram_gallery"),

    ("GET", "thumb"): ("all", "telegram_thumb"),
    ("GET", "image"): ("all", "telegram_image"),
    ("GET", "job"): ("owner", "telegram_job"),
    ("POST", "work"): ("owner", "telegram_work"),
    ("POST", "model"): ("owner", "telegram_model"),

    ("GET", "g_parties"): ("owner", "telegram_g_parties"),
    ("GET", "g_state"): ("owner", "telegram_g_state"),
    ("GET", "g_history"): ("owner", "telegram_g_history"),
    ("POST", "g_say"): ("owner", "telegram_g_say"),
    ("POST", "g_act"): ("owner", "telegram_g_act"),
    ("POST", "g_start"): ("all", "telegram_g_start"),
    ("GET", "picture"): ("owner", "telegram_picture"),

    ("POST", "creative"): ("all", "telegram_creative"),
    ("POST", "voice"): ("owner", "telegram_voice"),
    ("POST", "music"): ("all", "telegram_music"),
    ("POST", "share"): ("all", "telegram_share"),
    ("POST", "studio"): ("all", "telegram_studio"),
    ("GET", "settings"): ("all", "telegram_settings"),
    ("POST", "setting"): ("all", "telegram_setting"),
    ("POST", "access"): ("owner", "telegram_access"),
    ("POST", "fresh"): ("all", "telegram_fresh"),
    ("GET", "news"): ("all", "telegram_news"),
}
