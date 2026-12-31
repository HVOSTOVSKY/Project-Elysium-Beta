"""Cache text encoder outputs for repeated studio requests."""
from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from tempfile import NamedTemporaryFile

_log = logging.getLogger(__name__)


def _file(path):
    path = Path(path).resolve()
    stat = path.stat()
    return str(path), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


class TextCache:
    """Reuse the CottonMoss encoder output when only the schedule changes.
    Keep the last pair per family. Never store prompt text or pickle data on disk.
    """

    def __init__(self, engine, request, encoder, clip_type):
        self.keys: dict = {}
        self.hits: dict = {}
        self.threads = 0
        if (not encoder or not request.cache_text or not request.ddrk_profile
                or request.base not in ("Krea 2", "MOSS Image")
                or request.loras or request.lora_files or request.style_refs or request.references
                or request.reference or request.mask or request.hold or request.edit or request.moss_control):
            return
        try:
            import torch
            # Changing the CPU thread count shifts CottonMoss encoder outputs
            # by a few millionths even when the seed is fixed.
            self.threads = torch.get_num_threads()
            context = (2, request.base, str(clip_type), _file(request.model_path), _file(encoder),
                       engine.comfy_version(), engine.dynamic_vram, torch.__version__, self.threads)
        except OSError as error:
            _log.warning("кэш энкодера недоступен: %s", error)
            return
        for kind in ("prompt", "negative"):
            path = engine.out_dir.parent / ".imagine-text" / f"{request.base}-{kind}.safetensors"
            key = hashlib.sha256(repr((context, getattr(request, kind))).encode()).hexdigest()
            self.keys[kind] = (path, key)
            if not path.is_file():
                continue
            try:
                from safetensors import safe_open
                with safe_open(str(path), framework="pt", device="cpu") as data:
                    meta = data.metadata() or {}
                    if meta.get("key") != key:
                        continue
                    names = data.keys()
                    extra = {k: data.get_tensor(k) for k in names if k != "_tokens"}
                    extra.update({k: None for k in meta["empty"].split(",") if k})
                    self.hits[kind] = [[data.get_tensor("_tokens"), extra]]
            except Exception as error:  # noqa: BLE001 — rebuild a damaged cache from the prompt
                _log.warning("пересчитаю текст: %s", error)

    def encode(self, clip, request, kind):
        if kind in self.hits:
            return self.hits[kind]
        result = clip.encode_from_tokens_scheduled(clip.tokenize(getattr(request, kind)))
        if kind not in self.keys or len(result) != 1:
            return result
        path, key = self.keys[kind]
        try:
            from safetensors.torch import save_file
            tokens, extra = result[0]
            if extra.keys() - {"attention_mask", "pooled_output"}:
                return result
            values = {k: v.detach().cpu().contiguous() for k, v in extra.items() if v is not None}
            values["_tokens"] = tokens.detach().cpu().contiguous()
            empty = ",".join(k for k, v in extra.items() if v is None)
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
                temp = Path(tmp.name)
            try:
                save_file(values, str(temp), metadata={"key": key, "empty": empty})
                temp.replace(path)
            finally:
                temp.unlink(missing_ok=True)
        except Exception as error:  # noqa: BLE001 — caching is optional
            _log.warning("не сохранил кэш текста: %s", error)
        return result
