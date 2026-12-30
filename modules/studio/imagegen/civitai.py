"""Extend the local catalog with Civitai models and example recipes."""
from __future__ import annotations

import logging
import re
import shutil
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING

from ely.core.refusal import minor_in_art
from ely.kernel import Plugin, Risk, tool

from . import civitai_api as api
from .parts import family

if TYPE_CHECKING:
    from .registry import Registry

OFFER_TTL = 30 * 60
LOOKUPS = 6
_YES = re.compile(r"\b(да|ага|угу|давай|качай|скачивай|скачай|бери|ок|окей|го|конечно|"
                  r"можно|yes|ok)\b", re.I)
_NO = re.compile(r"\b(нет|не надо|не качай|не нужно|отмена|стоп)\b", re.I)
_SAFE_LEVELS = ("", "none", "0", "1")

class CivitaiMixin(Plugin):
    dir: Path
    log: logging.Logger
    _asked: dict

    if TYPE_CHECKING:
        registry: Registry
        def _allow_nsfw(self, scope: str = "") -> bool: ...
        def _scope(self) -> str: ...
        def _roots(self) -> list[str]: ...
        def _setting(self, key: str, default: str) -> str: ...
        def rescan(self, limit: int = 0, roots: list[str] | None = None) -> str: ...

    _civitai_sync = False

    def _civitai_state(self) -> tuple[dict, dict]:
        """Track download confirmations by scope and downloads by version."""
        if not hasattr(self, "_civitai_offers"):
            self._civitai_offers: dict = {}
            self._civitai_jobs: dict = {}
        return self._civitai_offers, self._civitai_jobs

    def _local_by(self, digest: str = "", sha256: str = ""):
        """Look up a registry entry by a ten-character AutoV2 prefix or full digest."""
        want = (sha256 or digest).lower()
        if not want:
            return None
        for entry in getattr(self.registry, "entries", []):
            own = str(getattr(entry, "sha256", "") or "").lower()
            if own and (own == want or (len(want) >= 10 and own.startswith(want))):
                return entry
        return None

    def _selected_base(self) -> str:
        """Find the base family selected in the menu to narrow the LoRA search."""
        name = self._setting("draw_model", "").strip().lower()
        if not name or name in ("авто", "auto"):
            return ""
        for entry in getattr(self.registry, "entries", []):
            if name in (str(entry.name).lower(), str(getattr(entry, "title", "")).lower()):
                return str(getattr(entry, "base", "") or "")
        return ""

    @staticmethod
    def _link(model_id, version_id=0, nsfw=False) -> str:
        site = "civitai.red" if nsfw else "civitai.com"
        tail = f"?modelVersionId={version_id}" if version_id else ""
        return f"https://{site}/models/{model_id}{tail}"

    def _card(self, version: dict) -> str:
        model = version.get("model") or {}
        f = api.primary_file(version)
        words = api.triggers(version)
        return (f"{model.get('name') or '?'} — {model.get('type') or '?'}, база "
                f"{version.get('baseModel') or '?'}, файл {f.get('name') or '?'} "
                f"({api.size_text(f.get('sizeKB') or 0)})"
                + (f", триггеры: {words}" if words else "")
                + f"\n{self._link(version.get('modelId'), version.get('id'), bool(model.get('nsfw')))}")

    @tool("Read the model information associated with a CivitAI reference link.")
    def civitai_reference(self, link: str) -> str:
        allow = self._allow_nsfw(self._scope())
        model_id, version_id = api.model_ref(link)
        if model_id:
            return self._model_reference(model_id, version_id, allow)
        number = api.image_id(link)
        if number is None:
            return "не вижу ссылки на картинку или модель Civitai"
        params = {"imageId": number, "withMeta": "true"}
        if allow:
            params["nsfw"] = "X"
        data = api.get("/images", params, profile=self)
        if data.get("_error"):
            return f"Civitai не ответил: {data['_error']}"
        items = data.get("items") or []
        if not items:
            return ("картинка не найдена: удалена, скрыта или взрослая — взрослое "
                    "Civitai отдаёт только с ключом")
        item = items[0]
        if not allow and str(item.get("nsfwLevel") or "").lower() not in _SAFE_LEVELS:
            return "эта картинка недоступна в текущем разговоре"

        meta = api.meta_of(item)
        prompt = str(meta.get("prompt") or "")
        if not prompt:
            return ("у картинки нет метаданных — автор их скрыл. Манеру можно "
                    "описать только по самой картинке: " + str(item.get("url") or ""))
        child = minor_in_art(prompt)
        if child:
            return (f"Не пересказываю: в промпте ребёнок («{child}») рядом с "
                    f"откровенным. Скажи человеку, что по такому референсу не рисуем.")

        prompt = re.sub(r"\s*<lora:[^>]+>", "", prompt).strip()
        rows = [f"Референс с Civitai, база {item.get('baseModel') or '?'}:",
                f"Промпт: {prompt[:1500]}"]
        if meta.get("negativePrompt"):
            rows.append(f"Негатив: {str(meta['negativePrompt'])[:500]}")
        nums = [f"{meta['steps']} шагов" if meta.get("steps") else "",
                f"CFG {meta['cfgScale']}" if meta.get("cfgScale") is not None else "",
                str(meta.get("sampler") or ""),
                f"{meta['width']}×{meta['height']}" if meta.get("width") else "",
                f"seed {meta['seed']}" if meta.get("seed") is not None else ""]
        rows.append("Числа: " + ", ".join(n for n in nums if n))
        rows += self._resource_rows(api.resources(meta), allow)
        rows.append("Это образец, а не готовый промпт: возьми замысел и манеру, "
                    "переложи под нашу модель (image_prompting). Нужного нет у нас — "
                    "предложи хозяину civitai_download.")
        saved = self._keep_picture(number, str(item.get("url") or ""))
        if saved:
            rows.append(f"Картинка сохранена: {saved}. Нарисовать ДРУГОЕ в её манере — "
                        f'imagine_draw(reference="{saved}", hold="style").')
        return "\n".join(rows)

    def _keep_picture(self, number: int, url: str) -> str:

        ext = url.rsplit(".", 1)[-1].lower() if "." in url.rsplit("/", 1)[-1] else "jpeg"
        dest = self.dir / "refs" / f"civitai-{number}.{ext if ext in ('jpeg', 'jpg', 'png', 'webp') else 'jpeg'}"
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists() or api.fetch_image(url, dest):
            return str(dest)
        return ""

    def _resource_rows(self, found: list[dict], allow: bool) -> list[str]:

        rows = ["Чем рисовано:"] if found else []
        budget = LOOKUPS
        stems: set[str] = set()
        for res in found:
            if not res["hash"] and not res["version_id"] and res["name"].lower() in stems:
                continue
            weight = f", вес {res['weight']}" if res.get("weight") is not None else ""
            local = self._local_by(digest=res["hash"]) if res["hash"] else None
            version: dict = {}
            if local is None and budget > 0 and (res["version_id"] or res["hash"]):
                budget -= 1
                path = (f"/model-versions/{res['version_id']}" if res["version_id"]
                        else f"/model-versions/by-hash/{res['hash']}")
                version = api.get(path, profile=self)
                if version.get("_error"):
                    version = {}
                f = api.primary_file(version)
                stems.add(re.sub(r"\.safetensors$", "", str(f.get("name") or "")).lower())
                sha = str((f.get("hashes") or {}).get("SHA256") or "")
                local = self._local_by(sha256=sha) if sha else None
            label = (res["name"] or (version.get("model") or {}).get("name")
                     or (f"{res['kind'] or 'ресурс'} версии {res['version_id']}"
                         if res["version_id"] else res["kind"]) or "?")
            if local is not None:
                rows.append(f"- {label}{weight} — есть у нас: {local.title or local.name}")
                continue
            if not version:
                rows.append(f"- {label}{weight} — нет у нас, карточку не нашла")
                continue
            if (version.get("model") or {}).get("nsfw") and not allow:
                rows.append(f"- {label}{weight} — нет у нас (карточка недоступна в этом разговоре)")
                continue
            kind = str((version.get("model") or {}).get("type") or res["kind"]).lower()
            same = self._same_base_model(str(version.get("baseModel") or "")) \
                if kind in ("checkpoint", "model", "diffusionmodel") else None
            if same is not None:
                rows.append(f"- {label} — этого файла нет, но база та же у нашей: "
                            f"{same.title or same.name}")
                continue
            f = api.primary_file(version)
            rows.append(f"- {label}{weight} — нет у нас: {version.get('baseModel') or '?'}, "
                        f"{api.size_text(f.get('sizeKB') or 0)}, "
                        f"civitai_download(version_id={version.get('id') or res['version_id']})")
        return rows

    def _same_base_model(self, base: str):
        """Reuse an installed model from the same family when possible."""
        if not base:
            return None
        for entry in getattr(self.registry, "entries", []):
            if entry.kind in ("checkpoints", "diffusion_models") and \
                    family(str(getattr(entry, "base", ""))).lower() == family(base).lower():
                return entry
        return None

    def _model_reference(self, model_id: int, version_id: int, allow: bool) -> str:
        if not version_id:
            model = api.get(f"/models/{model_id}", profile=self)
            if model.get("_error"):
                return f"Civitai не ответил: {model['_error']}"
            versions = model.get("modelVersions") or []
            if not versions:
                return "у модели нет версий"

            base = self._selected_base().lower()
            versions = [v for v in versions if str(v.get("baseModel", "")).lower() == base] or versions
            version = dict(versions[0], modelId=model_id,
                           model={"name": model.get("name"), "type": model.get("type"),
                                  "nsfw": model.get("nsfw")})
        else:
            version = api.get(f"/model-versions/{version_id}", profile=self)
            if version.get("_error"):
                return f"Civitai не ответил: {version['_error']}"
        if (version.get("model") or {}).get("nsfw") and not allow:
            return "эта модель недоступна в текущем разговоре"
        sha = str((api.primary_file(version).get("hashes") or {}).get("SHA256") or "")
        local = self._local_by(sha256=sha) if sha else None
        tail = (f"Уже есть у нас: {local.title or local.name}." if local else
                f"У нас нет. Подтянуть: civitai_download(version_id={version.get('id')}).")
        return self._card(version) + "\n" + tail

    @tool("Search CivitAI by query, asset type and base model.")
    def civitai_search(self, query: str, kind: str = "lora", base: str = "") -> str:
        allow = self._allow_nsfw(self._scope())
        kind_api = api.KINDS.get(str(kind or "lora").strip().lower(), "LORA")
        base = (base or "").strip() or self._selected_base()
        params = {"query": query.strip(), "types": kind_api, "baseModels": base,
                  "sort": "Most Downloaded", "limit": 10}
        if not allow:
            params["nsfw"] = "false"
        data = api.get("/models", params, profile=self)
        if data.get("_error"):
            return f"Civitai не ответил: {data['_error']}"
        rows = []
        for item in data.get("items") or []:
            if item.get("nsfw") and not allow:
                continue
            versions = item.get("modelVersions") or []
            if not versions or minor_in_art(str(item.get("name") or "")):
                continue
            v = versions[0]
            f = api.primary_file(v)
            sha = str((f.get("hashes") or {}).get("SHA256") or "")
            local = self._local_by(sha256=sha) if sha else None
            words = api.triggers(v)[:120]
            rows.append(f"- {item.get('name')} ({item.get('type')}, {v.get('baseModel')}) — "
                        f"{api.size_text(f.get('sizeKB') or 0)}"
                        + (f", триггеры: {words}" if words else "")
                        + (" — уже есть у нас" if local else f" — версия {v.get('id')}")
                        + f"\n  {self._link(item.get('id'), 0, bool(item.get('nsfw')))}")
            if len(rows) >= 6:
                break
        if not rows:
            return f"по «{query}» на Civitai ничего{' под ' + base if base else ''} не нашлось"
        head = f"Civitai по «{query}»" + (f", база {base}" if base else "") + ":"
        return "\n".join([head, *rows, "Скачать — civitai_download(version_id=…), "
                          "сначала покажи хозяину и спроси."])

    @tool("Review a CivitAI version and download it only with the user's confirmation. Check its "
          "size and license first.", risk=Risk.WRITE)
    def civitai_download(self, version_id: int = 0, confirm: bool = False) -> str:
        scope = self._scope()
        offers, jobs = self._civitai_state()
        if not version_id:
            return "\n".join(f"{v}: {t}" for v, t in jobs.items()) or "закачек нет"
        if not self._allow_nsfw(scope):
            return "качать модели может только хозяин и только в его чате"
        version = api.get(f"/model-versions/{int(version_id)}", profile=self)
        if version.get("_error"):
            return f"Civitai не ответил: {version['_error']}"
        kind = str((version.get("model") or {}).get("type") or "")
        folder = api.folder_for(kind)
        f = api.primary_file(version)
        if not folder or not f.get("name"):
            return f"тип «{kind or '?'}» Imagine не подключает — качать незачем"
        if not confirm:
            offers[scope] = (int(version_id), time.time())
            return (self._card(version) + "\nСпроси хозяина, качать ли: назови имя, "
                    f"размер и ссылку. После его «да» — civitai_download("
                    f"version_id={version_id}, confirm=true).")
        why = self._not_confirmed(scope, int(version_id))
        if why:
            return f"Не качаю: {why}"
        offers.pop(scope, None)
        return self.civitai_install(int(version_id), version)

    def civitai_install(self, version_id: int, version: dict | None = None, folder: str = "",
                        file_id: int = 0, name: str = "") -> str:

        _, jobs = self._civitai_state()
        if version is None:
            version = api.get(f"/model-versions/{int(version_id)}", profile=self)
            if version.get("_error"):
                return f"Civitai не ответил: {version['_error']}"

        folder = folder or api.folder_for(str((version.get("model") or {}).get("type") or ""))
        f = next((x for x in version.get("files") or [] if int(x.get("id") or 0) == file_id), {}) \
            if file_id else api.primary_file(version)
        if not folder or not f.get("name"):
            return "этот тип Imagine не подключает — качать незачем"
        tok = api.token(self)
        if not tok:
            return (f"нет ключа Civitai: хозяин кладёт {api.TOKEN_ENV}=… в "
                    f"$ELY_HOME/.env сам и перезапускает Элизиум. Ключ в чат не "
                    f"присылать.")
        roots = self._roots()
        if not roots:
            return "не задано, куда класть модели: [imagegen] roots в ely.toml"
        dest = Path(roots[0]) / folder / Path(name or str(f["name"])).name
        need = float(f.get("sizeKB") or 0) * 1024 + 2**30
        Path(roots[0]).mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(roots[0]).free < need:
            return f"на диске с моделями не хватит места: нужно {api.size_text(need / 1024)}"
        sha = str((f.get("hashes") or {}).get("SHA256") or "")
        url = str(f.get("downloadUrl") or f"https://civitai.com/api/download/models/{version_id}")

        jobs[int(version_id)] = f"качаю {dest.name}"
        if self._civitai_sync:
            return self._fetch(int(version_id), url, dest, sha, tok, roots[0])
        threading.Thread(target=self._fetch, name=f"civitai-{version_id}", daemon=True,
                         args=(int(version_id), url, dest, sha, tok, roots[0])).start()
        return (f"Качаю {dest.name} ({api.size_text(f.get('sizeKB') or 0)}) в фоне, "
                f"потом подключу к Imagine. Как идёт — civitai_download() без аргументов.")

    def _not_confirmed(self, scope: str, version_id: int) -> str:
        offers, _ = self._civitai_state()
        offered = offers.get(scope)
        if not offered or offered[0] != version_id:
            return "сначала покажи хозяину карточку (вызов без confirm)"
        if time.time() - offered[1] > OFFER_TTL:
            return "карточка устарела — покажи заново"
        said_at, said = (getattr(self, "_asked", {}) or {}).get(scope, (0.0, ""))
        if said_at <= offered[1]:
            return "хозяин ещё не ответил на карточку"
        if _NO.search(said) or not _YES.search(said):
            return f"хозяин не сказал «да» («{said[:60]}»)"
        return ""

    def _fetch(self, version_id: int, url: str, dest: Path, sha: str, tok: str,
               root: str) -> str:
        _, jobs = self._civitai_state()

        def progress(done: int, total: int) -> None:
            if total:
                jobs[version_id] = f"{dest.name}: {done * 100 // total}%"
        ok, msg = api.download(url, dest, sha, tok, progress)
        if not ok:
            jobs[version_id] = f"не вышло: {msg}"
            self.log.warning("civitai: %s", msg)
            return f"Не вышло: {msg}"
        found = self.rescan(limit=4, roots=[root])
        jobs[version_id] = f"готово: {msg}; реестр: {found}"
        self.log.info("civitai: скачано %s", msg)
        return f"Готово: {msg}. Реестр: {found}"
