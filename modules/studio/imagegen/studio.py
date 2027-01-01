"""Expose Imagine to the desktop and manage Eliza's art lessons."""
from __future__ import annotations

import contextvars
import logging
import re
import secrets
import threading
import time
from pathlib import Path
from stat import S_ISREG
from typing import TYPE_CHECKING

from ely.core.creative import creative
from ely.kernel import Plugin

from .shop import ShopMixin
from .techniques import Techniques

if TYPE_CHECKING:
    from .registry import Registry

STUDY_SCOPE = "will:art"
STUDIO_SCOPE = "desktop:imagine"
STUDY_BUDGET = 1800.0
_FILE = re.compile(r"^файл: (.+)$", re.M)
_log = logging.getLogger("ely.imagegen.studio")

EXACT_MODEL: contextvars.ContextVar[str] = contextvars.ContextVar("imagine_exact_model", default="")
EXACT_LORAS: contextvars.ContextVar[bool] = contextvars.ContextVar("imagine_exact_loras", default=False)

class StudioMixin(ShopMixin, Plugin):
    dir: Path
    log: logging.Logger
    registry: Registry

    _assistant_mode = ""

    def __init__(self):
        super().__init__()
        self._study_lock = threading.Lock()
        self._jobs: dict[str, dict] = {}
        self._jobs_lock = threading.RLock()
        self._assist_jobs: dict[tuple[str, str, str], dict] = {}
        self._comic_lock = threading.RLock()
        self._comic_books: dict[str, str] = {}
        self._comic_stops: dict[str, threading.Event] = {}
        self._studio_stop = threading.Event()

    @property
    def _studio_closed(self) -> bool:
        return self._studio_stop.is_set()

    def teardown(self):
        with self._jobs_lock:
            self._studio_stop.set()
            self._assist_jobs.clear()
            for flag in self._comic_stops.values():
                flag.set()
            pending = [(key, job["scope"]) for key, job in self._jobs.items() if "finished" not in job]
        for key, scope in pending:
            creative.cancel(key, {scope})
        super().teardown()

    if TYPE_CHECKING:
        _prompted: dict[str, tuple]
        _prompted_negative: dict[str, str]
        _prompted_recipes: dict[str, tuple]
        _prompt_tried: dict[str, float]
        _prompt_fallback: set[str]
        _asked: dict[str, tuple[float, str]]
        _frames: dict[str, dict]

        def imagine_draw(self, prompt: str = "", model: str = "", **kw) -> str: ...
        def image_prompting(self, description: str, model: str = "", **kw) -> str: ...
        def prepared_prompt(self, scope: str = "") -> tuple[str, str]: ...
        def _setting(self, key: str, default: str) -> str: ...
        def _allow_nsfw(self, scope: str = "") -> bool: ...
        def _local_by(self, digest: str = "", sha256: str = ""): ...
        def _civitai_state(self) -> tuple[dict, dict]: ...
        def civitai_install(self, version_id: int, version: dict | None = None, folder: str = "",
                            file_id: int = 0, name: str = "") -> str: ...

    def _draw_in(self, scope: str, role: str, **kw) -> tuple[str, str]:
        """Run imagine_draw under the supplied scope and role, returning the path and reply."""
        from ely.core.scope import reset_role, reset_scope, set_role, set_scope
        scope_token, role_token = set_scope(scope), set_role(role)
        model_token = EXACT_MODEL.set(str(kw.get("model") or ""))
        loras_token = EXACT_LORAS.set("loras" in kw)
        try:
            said = self.imagine_draw(**kw)
        finally:
            EXACT_LORAS.reset(loras_token)
            EXACT_MODEL.reset(model_token)
            reset_role(role_token)
            reset_scope(scope_token)
        found = _FILE.search(said or "")
        path = found.group(1).strip() if found else ""
        return (path if path and Path(path).is_file() else ""), said

    def study_draw(self, prompt: str, model: str) -> str:
        """Render a study under the guest role to exclude restricted models."""
        path, said = self._draw_in(STUDY_SCOPE, "guest", prompt=prompt, model=model)
        if not path:
            self.log.info("учёба: проба не нарисовалась — %s", (said or "")[:200])
        return path

    def art_study(self, draw: bool, vision: bool) -> dict:
        """Run one resource-intensive art lesson at a time."""
        from . import art
        if not self._study_lock.acquire(blocking=False):
            return {"ok": False, "why": "урок уже идёт"}
        try:
            return art.study(self, draw=draw, vision=vision,
                             deadline=time.monotonic() + STUDY_BUDGET)
        except Exception as fault:                       # noqa: BLE001 - Keep initiative running if learning fails
            self.log.warning("учёба картинкам сорвалась: %s", fault)
            return {"ok": False, "why": str(fault)[:200]}
        finally:
            self._study_lock.release()

    @property
    def techniques(self) -> Techniques:
        return Techniques(self.dir)

    def learned(self, base: str, asked: str) -> str:

        if not base:
            return ""
        book = self.techniques
        cards = book.pick(base, asked)
        if not cards:
            return ""
        book.mark_used([c["id"] for c in cards])
        self.log.info("промпт: приёмы из учёбы — %s", "; ".join(c["technique"] for c in cards))
        return ("\n\nOptional Civitai techniques for this model:\n"
                + book.lines(cards))

    def split_loras(self, raw: str) -> list[str]:

        from .choose import split_loras
        return split_loras(raw, self.registry)

    def imagine_api(self, data: dict) -> dict:
        action = str(data.get("action") or "")
        if action.startswith("comic_"):
            from ely.core.scope import current_role

            from .comics.batch import submit
            from .comics.story import handle
            if current_role() != "admin" or self._guest_scope(data):
                return {"error": "Imagine Comics requires the local workstation."}
            try:
                if action == "comic_space":
                    from .comics.space import handle as workspace
                    return workspace(self, data)
                if action in ("comic_batch", "comic_stop", "comic_train"):
                    return submit(self, data)
                if action in ("comic_plan", "comic_review"):
                    return handle(self, data)
            except (ValueError, OSError, TypeError, OverflowError) as error:
                return {"error": str(error)}
        handler = {
            "catalog": self._api_catalog, "draw": self._api_draw, "job": self._api_job,
            "gallery": self._api_gallery, "passport": self._api_passport,
            "assist_start": self._api_assist_job, "assist_status": self._api_assist_job,
            "assist": self._api_assist, "techniques": self._api_techniques,
            "civitai_search": self._api_search, "civitai_digest": self._api_digest,
            "civitai_updates": self._api_updates, "civitai_install": self._api_install,
            "browse": self._api_browse, "model": self._api_model, "feed": self._api_feed,
            "thumb": self._api_thumb, "installed": self._api_installed, "cover": self._api_cover,
            "remove": self._api_remove, "gallery_delete": self._api_gallery_delete,
            "resources": self._api_resources,
            "bundle": self._api_bundle,
        }.get(action)
        if handler is None:
            return {"error": f"нет действия «{action}»"}
        try:
            return handler(data)
        except (ValueError, OSError) as error:
            return {"error": str(error)}

    @staticmethod
    def _guest_scope(data: dict) -> str:

        return str(data.get("_scope") or "")

    def _allow_in(self, scope: str) -> bool:
        from ely.core.scope import reset_role, reset_scope, set_role, set_scope
        scope_token, role_token = set_scope(scope), set_role("guest")
        try:
            return self._allow_nsfw(scope)
        finally:
            reset_role(role_token)
            reset_scope(scope_token)

    def _api_catalog(self, data: dict) -> dict:
        from ely.core.scope import current_role

        def row(e) -> dict:
            return {"name": e.name, "title": e.title or e.name, "base": e.base, "nsfw": e.nsfw,
                    "size_gb": e.size_gb, "steps": e.steps, "cfg": e.cfg, "sampler": e.sampler,
                    "sizes": e.sizes, "triggers": e.triggers[:6], "model_id": e.model_id,
                    "version": e.version, "about": e.about[:200], "tool": e.is_tool()}
        def model_row(e) -> dict:
            from .choose import _best_size

            auto = list(_best_size(e))
            example = list(e.sizes[0]) if e.sizes else None
            if example == auto or (example and (
                    len(example) != 2 or self._check_numbers(*example, 0, 0))):
                example = None
            return {**row(e), "auto_size": auto, "example_size": example}

        scope = self._guest_scope(data)
        if scope:

            allow = self._allow_in(scope)
            return {"models": [model_row(e) for e in self.registry.models() if allow or not e.nsfw],
                    "loras": [row(e) for e in self.registry.loras(allow_nsfw=allow)],
                    "menu": "", "comfy": {"present": False, "alive": False}}
        bundles = self._bundle_store() if current_role() == "admin" else None
        return {"models": [model_row(e) for e in self.registry.models()],
                "loras": [row(e) for e in self.registry.loras()],
                "menu": self._setting("draw_model", ""),
                "bundles": bundles.state() if bundles else {},
                "comfy": {"present": self._comfy() is not None,
                          "alive": bool(self._comfy() and self._comfy().alive())}}

    def _bundle_store(self):
        """Share one stored selection between the studio and chat when a store exists."""
        from .bundles import ImageBundles

        bundles = getattr(self, "bundles", None)
        if bundles is None and getattr(self, "store", None) is not None:
            bundles = self.bundles = ImageBundles(self.store, self.registry)
        return bundles

    def _api_bundle(self, data: dict) -> dict:
        from ely.core.scope import current_role

        if self._guest_scope(data) or current_role() != "admin":
            raise ValueError("подборки меняет только хозяин")
        bundles = self._bundle_store()
        if bundles is None:
            raise ValueError("хранилище подборок недоступно")
        op = str(data.get("op") or "")
        if op == "set":
            state = bundles.set(data.get("model", ""), data.get("loras", []))
        elif op == "save":
            state = bundles.save(data.get("name", ""), data.get("model", ""), data.get("loras", []))
        elif op == "activate":
            state = bundles.activate(str(data.get("name") or ""))
        elif op == "get":
            return bundles.state()
        else:
            raise ValueError(f"нет действия подборки «{op}»")

        bundles.store.set_user_setting("global", "draw_backend", "imagine")
        return state

    def _api_draw(self, data: dict) -> dict:

        prompt = str(data.get("prompt") or "").strip()
        if not prompt:
            raise ValueError("пустой промпт")
        kw = {k: data[k] for k in ("negative", "model", "loras", "sampler", "reference", "hold")
              if data.get(k)}
        if "loras" in data:
            kw["loras"] = str(data["loras"] or "")
        kw.update({k: int(data[k]) for k in ("width", "height", "seed", "steps") if data.get(k)})
        kw.update({k: float(data[k]) for k in ("denoise", "hold_strength") if data.get(k)})
        if data.get("edit"):
            kw["edit"] = True
            if "references" in data:
                kw["references"] = data["references"]
        comfy = str(data.get("backend") or "") == "comfy"
        scope = self._guest_scope(data)
        # A lost mask can overwrite the entire frame. Reject incompatible
        # modes before queuing the request or releasing VRAM.
        if data.get("mask"):
            if scope or comfy or kw.get("edit") or kw.get("hold") or not kw.get("reference"):
                raise ValueError("Для маски нужен образец в личной студии Imagine без других режимов")
            kw["mask"] = str(data["mask"])
        if data.get("ddrk_profile") or data.get("cfg"):
            from .ddrk import profile_error
            profile = str(data.get("ddrk_profile") or "")
            cfg = float(data.get("cfg") or 0)
            if comfy:
                raise ValueError("Профили DDRK доступны в Imagine")
            problem = profile_error(profile, cfg=cfg, reference=kw.get("reference") or kw.get("hold"),
                                    **{k: kw[k] for k in ("edit", "mask", "loras", "sampler", "steps") if k in kw})
            if problem:
                raise ValueError(problem)
            kw.update(ddrk_profile=profile, cfg=cfg)
        if comfy and scope:
            raise ValueError("ComfyUI — только у хозяина")
        if comfy:

            missing = [name for key, name in (("reference", "образец"), ("hold", "образец"),
                                              ("edit", "правку"), ("loras", "LoRA")) if kw.get(key)]
            if missing:
                raise ValueError(f"ComfyUI не берёт {', '.join(dict.fromkeys(missing))} — "
                                 f"это умеет только Imagine")
            if self._comfy() is None:
                raise ValueError("плагин ComfyUI не загружен")
        job = "j" + secrets.token_hex(12)

        def cancelled() -> None:
            with self._jobs_lock:
                self._jobs[job].update(state="ошибка", text="Отменено", finished=time.time())

        def run() -> None:
            with self._jobs_lock:
                if self._studio_closed:
                    cancelled()
                    return
                self._jobs[job]["started"] = time.time()
            try:
                path, said = (self._comfy_draw(prompt, kw) if comfy else
                              self._draw_in(scope or STUDIO_SCOPE, "guest" if scope else "admin",
                                            prompt=prompt, **kw))
            except Exception as fault:                   # noqa: BLE001 - Report the error to the studio and keep the worker alive
                self.log.warning("студия: рисование сорвалось: %s", fault)
                path, said = "", f"не вышло: {fault}"
            with self._jobs_lock:
                self._jobs[job].update(state="готово" if path else "ошибка", text=said, path=path, finished=time.time())
        with self._jobs_lock:
            if self._studio_closed:
                raise ValueError("Студия Imagine закрыта")
            cutoff = time.time() - 86400
            for key, row in list(self._jobs.items()):
                if "paths" not in row and row.get("finished", cutoff) < cutoff:
                    del self._jobs[key]
            self._jobs[job] = {"state": "идёт", "at": time.time(), "text": "", "path": "", "scope": scope}
            try:
                creative.submit(job, "imagine", scope, run, cancelled)
            except (RuntimeError, ValueError) as exc:
                self._jobs.pop(job, None)
                raise ValueError(str(exc)) from exc
        return {"job": job}

    def _comfy(self):
        app = getattr(self, "app", None)
        entry = app.registry.plugins.get("comfyui") if app else None
        plug = getattr(entry, "instance", None) if entry else None
        return plug if plug is not None and hasattr(plug, "studio_draw") else None

    def _comfy_draw(self, prompt: str, kw: dict) -> tuple[str, str]:

        from ely.core.scope import reset_role, reset_scope, set_role, set_scope
        args = {k: kw[k] for k in ("negative", "model", "seed", "width", "height", "steps") if k in kw}
        scope_token, role_token = set_scope(STUDIO_SCOPE), set_role("admin")
        try:
            said = self._comfy().studio_draw(prompt=prompt, **args)
        finally:
            reset_role(role_token)
            reset_scope(scope_token)
        found = [line[6:].strip() for line in (said or "").splitlines() if line.startswith("MEDIA:")]
        path = next((p for p in reversed(found) if Path(p).is_file()), "")
        return path, said

    def _api_job(self, data: dict) -> dict:
        with self._jobs_lock:
            job = self._jobs.get(str(data.get("job") or ""), {}).copy()
        if not job or job.get("scope", "") != self._guest_scope(data):
            raise ValueError("нет такой задачи")
        return {**{k: v for k, v in job.items() if k not in {"scope", "finished"}},
                "position": creative.position(data.get("job")),
                "work_seconds": round(job.get("finished", time.time()) - job["started"])
                if job.get("started") else 0,
                "seconds": round(job.get("finished", time.time()) - job["at"])}

    def _out(self) -> Path:
        return Path(self.dir) / "out"

    def _comfy_out(self) -> Path | None:
        comfy = self._comfy()
        raw = getattr(comfy, "output_dir", None)
        if not isinstance(raw, (str, Path)) or not str(raw).strip():
            return None
        try:
            out = Path(raw).expanduser()
            return out if out.is_dir() else None
        except (OSError, RuntimeError, ValueError):
            return None

    @staticmethod
    def _gallery_files(directory: Path):
        try:
            for path in directory.iterdir():
                if path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
                    continue
                try:
                    info = path.lstat()
                except OSError:
                    # A render may have been moved since the directory was listed.
                    continue
                if S_ISREG(info.st_mode):
                    yield info.st_mtime, path
        except OSError:
            # One unavailable library must not hide the other one.
            return

    def _shared_output(self, comfy_dir: Path | None) -> bool:
        try:
            return comfy_dir is not None and self._out().samefile(comfy_dir)
        except OSError:
            return False

    def _api_gallery(self, data: dict) -> dict:
        scope, source = self._guest_scope(data), data.get("by")
        start = max(0, int(data.get("offset") or 0))
        count = max(0, min(int(data.get("limit") or 60), 200))
        comfy_dir = self._comfy_out()
        shared = self._shared_output(comfy_dir)
        files = list(self._gallery_files(self._out()))
        if not scope and comfy_dir and not shared:
            files.extend(self._gallery_files(comfy_dir))
        files.sort(reverse=True)

        # Only filtered views require reading older passports to count matching images.
        filtered = bool(scope or source)
        total = 0 if filtered else len(files)
        if not filtered:
            files = files[start:start + count]
        rows: list[dict] = []
        for stamp, path in files:
            comfy = not shared and path.parent == comfy_dir
            card = {} if comfy else self._passport_of(path)
            if scope and card.get("scope") != scope:
                continue
            origin = card.get("scope")
            by = ("ComfyUI" if comfy or (shared and not origin) else
                  "учёба" if origin == STUDY_SCOPE else
                  "студия" if origin == STUDIO_SCOPE else "чат")
            if source and by != source:
                continue
            if filtered:
                total += 1
                if total <= start or len(rows) >= count:
                    continue
            req = card.get("request") or {}
            rows.append({"path": str(path), "at": stamp,
                         "model": Path(str(req.get("model_path") or "")).stem,
                         "prompt": str(req.get("prompt") or "")[:300],
                         "seed": req.get("seed"), "by": by})
        return {"total": total, "images": rows}

    @staticmethod
    def _passport_of(path: Path) -> dict:
        try:
            import json
            sidecar = path.with_suffix(".json")
            if not S_ISREG(sidecar.lstat().st_mode):
                return {}
            got = json.loads(sidecar.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            return {}
        if not isinstance(got, dict):
            return {}
        request = got.get("request")
        if not isinstance(request, dict):
            got.pop("request", None)
        elif not isinstance(request.get("loras"), list):
            request.pop("loras", None)
        return got

    def _api_passport(self, data: dict) -> dict:
        path = Path(str(data.get("path") or ""))
        comfy_dir = self._comfy_out()
        parent = path.parent.resolve()
        if parent == self._out().resolve():
            return {"passport": self._passport_of(path)}
        if comfy_dir and parent == comfy_dir.resolve():
            return {"passport": {}}
        raise ValueError("картинка не из Imagine")

    def _api_assist_job(self, data: dict) -> dict:
        """Reserve a prompt ticket before the slow call. Never use the drawing queue."""
        actor = str(data.get("_actor") or "")
        ticket = str(data.get("job") or "")
        if not actor or not re.fullmatch("[a-f0-9]{32}", ticket):
            raise ValueError("Неверный номер задачи")
        # Telegram supplies the authenticated user. A role change invalidates access.
        key = (actor, self._guest_scope(data), ticket)
        with self._jobs_lock:
            jobs = self._assist_jobs
            now = time.monotonic()
            for old in list(jobs):
                if now - jobs[old].get("finished", now) >= 3600:
                    del jobs[old]
            if data["action"] == "assist_status":
                return dict(jobs[key]["result"]) if key in jobs else {"state": "missing"}
            if self._studio_closed:
                raise ValueError("Студия остановлена")
            if key in jobs:
                return {"job": ticket}
            if not any(str(data.get(field) or "").strip() for field in ("ask", "prompt")):
                raise ValueError("нечего готовить")
            active = [k for k, item in jobs.items() if "finished" not in item]
            if any(k[0] == actor for k in active):
                raise ValueError("Элиза уже готовит твой промпт")
            if len(active) >= 4:
                raise ValueError("Элиза занята. Попробуй чуть позже.")
            if len(jobs) >= 64:
                oldest = min(jobs, key=lambda k: jobs[k].get("finished", float("inf")))
                del jobs[oldest]
            jobs[key] = {"result": {"state": "running"}}
            try:
                threading.Thread(target=self._finish_assist, args=(key, dict(data)),
                                 name="imagine-assist", daemon=True).start()
            except RuntimeError as exc:
                del jobs[key]
                raise ValueError("Не удалось запустить подготовку промпта") from exc
        return {"job": ticket}

    def _finish_assist(self, key: tuple[str, str, str], data: dict) -> None:
        if self._studio_closed:
            return
        try:
            prepared = self._api_assist(data)
            result = {"state": "done", "prompt": prepared["prompt"], "negative": prepared["negative"]}
        except ValueError as exc:
            result = {"state": "failed", "message": str(exc)[:400]}
        except Exception as exc:
            _log.warning("Prompt preparation failed (%s)", type(exc).__name__)
            result = {"state": "failed", "message": "Не удалось подготовить промпт. Попробуй ещё раз."}
        with self._jobs_lock:
            if key in self._assist_jobs and not self._studio_closed:
                self._assist_jobs[key] = {"result": result, "finished": time.monotonic()}

    def _api_assist(self, data: dict) -> dict:

        ask = str(data.get("ask") or "").strip()
        current = str(data.get("prompt") or "").strip()
        if not ask and not current:
            raise ValueError("нечего готовить")
        description = (f"{ask}\nOriginal prompt (keep everything outside the requested change)\n{current}"
                       if current and ask else ask or current)
        from copy import copy

        from ely.core.scope import reset_role, reset_scope, set_role, set_scope

        request = copy(self)
        request._assistant_mode = "edit" if current and ask else "idea"
        request._prompted, request._prompted_negative = {}, {}
        request._prompted_recipes, request._prompt_tried = {}, {}
        request._prompt_fallback = set()
        request._asked, request._frames = {}, {}
        guest = self._guest_scope(data)
        scope = guest or STUDIO_SCOPE
        token = set_scope(scope)
        role = set_role("guest") if guest else None
        model_token = EXACT_MODEL.set(str(data.get("model") or ""))
        loras_token = EXACT_LORAS.set("loras" in data)
        try:
            said = request.image_prompting(description, model=str(data.get("model") or ""),
                                           negative=str(data.get("negative") or ""),
                                           loras=str(data.get("loras") or ""))
            prompt, negative = request.prepared_prompt(scope)
        finally:
            EXACT_LORAS.reset(loras_token)
            EXACT_MODEL.reset(model_token)
            if role is not None:
                reset_role(role)
            reset_scope(token)
        if not prompt:
            raise ValueError(f"Prompt preparation failed. {(said or '')[:300]}")
        return {"prompt": prompt, "negative": negative, "notes": said}

    def _api_techniques(self, _data: dict) -> dict:
        return {"techniques": list(reversed(self.techniques.all()))}

    def _bases(self) -> list[str]:
        """Summarize the available base families using registered models."""
        seen: list[str] = []
        for e in self.registry.models():
            if e.base and e.base not in seen:
                seen.append(e.base)
        return seen

    def _offer(self, item: dict, allow: bool) -> dict | None:
        from ely.core.refusal import minor_in_art

        from . import civitai_api as api
        versions = item.get("modelVersions") or []
        if not versions or (item.get("nsfw") and not allow) or minor_in_art(str(item.get("name") or "")):
            return None
        v = versions[0]
        f = api.primary_file(v)
        sha = str((f.get("hashes") or {}).get("SHA256") or "")
        images = [i for i in v.get("images") or [] if str(i.get("nsfwLevel") or "None") == "None"
                  or allow]
        return {"model_id": item.get("id"), "version_id": v.get("id"), "name": item.get("name"),
                "version": v.get("name"), "type": item.get("type"), "base": v.get("baseModel"),
                "size": api.size_text(f.get("sizeKB") or 0), "nsfw": bool(item.get("nsfw")),
                "triggers": api.triggers(v)[:160],
                "downloads": (item.get("stats") or {}).get("downloadCount"),
                "have": bool(sha and self._local_by(sha256=sha)),
                "preview": str(images[0].get("url") or "") if images else "",
                "link": f"https://civitai.com/models/{item.get('id')}?modelVersionId={v.get('id')}"}

    def _models_query(self, params: dict) -> list[dict]:
        from . import civitai_api as api
        allow = True
        got = api.get("/models", {**params, "limit": params.get("limit", 12)}, profile=self)
        if got.get("_error"):
            raise ValueError(f"Civitai не ответил: {got['_error']}")
        return [o for o in (self._offer(i, allow) for i in got.get("items") or []) if o]

    def _api_search(self, data: dict) -> dict:
        from . import civitai_api as api
        kind = api.KINDS.get(str(data.get("kind") or "lora").lower(), "LORA")
        return {"items": self._models_query({
            "query": str(data.get("query") or "").strip(), "types": kind,
            "baseModels": str(data.get("base") or "").strip(), "sort": "Most Downloaded"})}

    def _api_digest(self, data: dict) -> dict:
        """Find this week's most downloaded models and LoRAs compatible with local families."""
        period = str(data.get("period") or "Week")
        out = []
        for base in self._bases()[:6]:
            for kind in ("Checkpoint", "LORA"):
                rows = self._models_query({"types": kind, "baseModels": base, "period": period,
                                           "sort": "Most Downloaded", "limit": 6})
                out += [r for r in rows if not r["have"]]
        return {"bases": self._bases(), "items": out}

    def _api_updates(self, _data: dict) -> dict:
        """List installed assets with newer Civitai versions."""
        from . import civitai_api as api
        out = []
        for e in [*self.registry.models(), *self.registry.loras()]:
            if not e.model_id:
                continue
            card = api.get(f"/models/{e.model_id}", profile=self)
            versions = card.get("modelVersions") or []
            if card.get("_error") or not versions:
                continue
            newest = versions[0]
            ours = next((v for v in versions if v.get("name") == e.version), None)
            if newest.get("name") == e.version or ours is None \
                    or str(newest.get("baseModel") or "") != str(ours.get("baseModel") or ""):

                continue
            out.append({"title": e.title or e.name, "ours": e.version, "newest": newest.get("name"),
                        "version_id": newest.get("id"), "base": e.base,
                        "size": api.size_text(api.primary_file(newest).get("sizeKB") or 0),
                        "link": f"https://civitai.com/models/{e.model_id}?modelVersionId={newest.get('id')}"})
        return {"items": out}

    def _api_install(self, data: dict) -> dict:
        version_id = int(data.get("version_id") or 0)
        if not version_id:
            _, jobs = self._civitai_state()
            return {"jobs": {str(k): v for k, v in jobs.items()}}

        return {"text": self.install_with_parts(version_id)}
