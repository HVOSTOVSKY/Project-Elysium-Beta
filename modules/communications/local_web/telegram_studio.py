"""Provide Imagine controls in the Mini App."""
from __future__ import annotations

import json
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

KINDS = ("all", "lora", "checkpoint", "slider", "tool")

GUEST = ("catalog", "draw", "job", "gallery", "gallery_delete", "assist", "assist_start", "assist_status")
HOLDS = ("", "style", "structure", "character")

def _text(limit: int) -> Callable[[Any], str]:
    return lambda v: str(v or "")[:limit]

def _int(v: Any) -> int:
    text = str(v if v is not None else "").strip()
    if not text.lstrip("-").isdigit():
        raise ValueError(f"не число: {text[:20]}")
    return int(text)

def _one_of(*allowed: str) -> Callable[[Any], str]:
    def check(v: Any) -> str:
        if str(v or "") not in allowed:
            raise ValueError(f"нет такого значения: {str(v)[:30]}")
        return str(v or "")
    return check

def _resources(v: Any) -> list:
    out = []
    for r in (v if isinstance(v, list) else [])[:12]:
        if isinstance(r, dict):
            out.append({k: r[k] for k in ("version_id", "hash", "name", "kind", "weight") if k in r
                        and isinstance(r[k], (str, int, float))})
    return out

def _bundle_rows(value: Any) -> list:
    if not isinstance(value, list):
        raise ValueError("LoRA подборки должны быть списком")
    rows = []
    for row in value:
        if not isinstance(row, dict):
            raise ValueError("LoRA подборки указана неверно")
        clean: dict = {"name": _text(200)(row.get("name"))}
        if "weight" in row:
            try:
                weight = float(row["weight"])
            except (TypeError, ValueError) as error:
                raise ValueError("неверный вес LoRA") from error
            if not math.isfinite(weight):
                raise ValueError("неверный вес LoRA")
            clean["weight"] = weight
        rows.append(clean)
    return rows

FIELDS: dict[str, dict[str, Callable[[Any], Any]]] = {
    "catalog": {}, "techniques": {}, "installed": {},
    "job": {"job": _text(40)},
    "gallery": {"offset": _int, "limit": lambda v: max(1, min(60, _int(v))),
                "by": _one_of("", "чат", "студия", "учёба", "ComfyUI")},
    "assist": {"ask": _text(2000), "prompt": _text(6000), "model": _text(200), "loras": _text(2000)},
    "browse": {"kind": _one_of(*KINDS), "base": _text(40), "period": _text(12), "sort": _text(30),
               "query": _text(80), "cursor": _text(200)},
    "feed": {"image_id": _int, "sort": _text(30), "period": _text(12), "nsfw": _one_of("None", "Soft", "Mature", "X"),
             "base": _text(40), "with_prompt": bool, "cursor": _text(200)},
    "model": {"model_id": _int, "version": _text(120)},
    "bundle": {"op": _one_of("get", "set", "save", "activate"), "name": _text(60),
               "model": _text(200), "loras": _bundle_rows},
    "cover": {"model_id": _int, "version": _text(120), "base": _text(40)},
    "resources": {"items": _resources},
    "thumb": {"url": _text(600)},
    "civitai_install": {"version_id": _int},
    "civitai_updates": {},
    "remove": {"path": _text(1000)},
}

class TelegramStudio:
    """Expose the desktop image studio on mobile through LocalWebPlugin."""

    _imagine: Any
    _imagine_call: Any
    _picture: Any
    _loras: Any

    def _reference(self, raw: str) -> str:
        """Use a gallery image or a cached Civitai download as a reference."""
        plug = self._imagine()
        path = Path(raw).resolve()
        cache = (Path(plug.dir) / "civitai-cache").resolve()
        if path.parent == cache and path.is_file():
            return str(path)
        return str(self._picture(raw))

    @staticmethod
    def _scope_of(auth: dict) -> str:
        return f"telegram:{int(auth['user']['id'])}"

    def _own_picture(self, auth: dict, raw: str) -> Path:

        path = self._picture(raw)
        if auth.get("owner"):
            return path
        try:
            card = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            card = {}
        if not isinstance(card, dict) or card.get("scope") != self._scope_of(auth):
            raise PermissionError("это не твоя картинка")
        return path

    def telegram_studio(self, auth: dict, data: dict) -> dict:
        action = str(data.get("action") or "")
        guest = not auth.get("owner")
        if guest and action not in GUEST:
            raise PermissionError("это доступно только хозяину")
        if action == "comic_space":
            keys = ("op", "key", "model", "idea", "style", "count", "per", "script", "slot", "rev", "shot", "line")
            return self._imagine_call({"action": action, **{k: data[k] for k in keys if k in data}})
        if action == "photo_upload":
            return self._photo_upload(auth, data)
        if action == "draw":
            task = self._studio_draw(data, auth)
        elif action == "gallery_delete":
            task = {"action": action, "path": str(self._own_picture(auth, str(data.get("path") or "")))}
        else:
            if action == "assist_start":
                fields = {**FIELDS["assist"], "job": _text(33)}
            elif action == "assist_status":
                fields = {"job": _text(33)}
            else:
                fields = FIELDS.get(action)
            if fields is None:
                raise ValueError(f"нет действия «{action[:30]}»")
            task = {"action": action}
            for key, check in fields.items():
                if data.get(key) not in (None, ""):
                    task[key] = check(data[key])
            if action in ("assist_start", "assist_status"):
                task["_actor"] = self._scope_of(auth)
            if action in ("assist", "assist_start") and "loras" in data:
                task["loras"] = self._loras(str(data.get("loras") or ""))
        if guest:

            task["_scope"] = self._scope_of(auth)
        return self._imagine_call(task)

    def _photo_dir(self, auth):
        return Path(self._imagine().dir) / "edit-inbox" / str(int(auth["user"]["id"]))

    def _photo_upload(self, auth, data):
        import base64
        import io
        import uuid

        from PIL import Image

        raw = str(data.get("jpeg") or "")
        if not raw or len(raw) > 1_900_000:
            raise ValueError("Слишком большой файл")
        try:
            blob = base64.b64decode(raw, validate=True)
            with Image.open(io.BytesIO(blob), formats=["JPEG"]) as image:
                if max(image.size) > 3072:
                    raise ValueError("Слишком большое изображение")
                image.load()
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            raise ValueError("Не удалось прочитать фото") from exc
        folder = self._photo_dir(auth)
        folder.mkdir(parents=True, exist_ok=True)
        token = uuid.uuid4().hex
        (folder / (token + ".jpg")).write_bytes(blob)
        return {"photo": "upload:" + token}

    def _edit_source(self, auth, raw):
        import re

        if not isinstance(raw, str):
            raise ValueError("Неверное фото")
        if re.fullmatch(r"upload:[0-9a-f]{32}", raw):
            path = self._photo_dir(auth) / (raw[7:] + ".jpg")
            if not path.is_file() or path.is_symlink():
                raise ValueError("Загрузи фото снова")
            return str(path)
        return self._reference(raw)

    def _studio_draw(self, data: dict, auth: dict) -> dict:
        task: dict = {"action": "draw"}
        for key in ("prompt", "negative", "model", "sampler"):
            if isinstance(data.get(key), str) and data[key].strip():
                task[key] = data[key][:6000]
        for key in ("width", "height", "seed", "steps"):
            if str(data.get(key) or "").strip():
                task[key] = _int(data[key])
        if "steps" in task:
            task["steps"] = max(1, min(80, task["steps"]))
        for key in ("width", "height"):
            if key in task:
                task[key] = max(256, min(2048, task[key]))
        if str(data.get("backend") or "") == "comfy":
            if not auth.get("owner"):
                raise PermissionError("ComfyUI — только у хозяина")
            task["backend"] = "comfy"

        if "loras" in data:
            task["loras"] = self._loras(str(data.get("loras") or ""))
        if "references" in data:
            if not auth.get("owner"):
                raise PermissionError("Qwen Image 2.1 доступна только хозяину")
            refs = data["references"]
            if not isinstance(refs, list) or not 1 <= len(refs) <= 10:
                raise ValueError("Нужно от 1 до 10 фото")
            task.update(edit=True, references=[self._edit_source(auth, r) for r in refs])
            task.pop("backend", None)
        elif data.get("reference"):
            task["reference"] = (self._reference(str(data["reference"])) if auth.get("owner")
                                 else str(self._own_picture(auth, str(data["reference"]))))
            hold = str(data.get("hold") or "")
            if hold == "edit":
                task["edit"] = True
            elif hold:
                task["hold"] = _one_of(*HOLDS)(hold)
        return task
