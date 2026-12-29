"""Limit access to personal desktop voices in the Mini App studio to the owner."""
from __future__ import annotations

import base64
from typing import Any

from ely.core.creative import creative


class TelegramCreative:
    _scope_of: Any
    voice_studio: Any
    _vs_file: Any

    def telegram_creative(self, auth: dict, data: dict) -> dict:
        scopes = {self._scope_of(auth)}
        if auth.get("owner"):
            scopes.add("")
        if data.get("action") == "cancel":
            if not creative.cancel(str(data.get("id")), scopes):
                raise ValueError("Задание уже выполняется или недоступно")
        elif data.get("action") != "list":
            raise ValueError("Нет такого действия")
        return {"jobs": creative.rows(scopes)}

    def telegram_voice(self, auth: dict, data: dict) -> dict:
        if not auth.get("owner"):
            raise PermissionError("Голоса доступны только владельцу")
        action = str(data.get("action"))
        if action == "play":
            path = self._vs_file(str(data.get("id")))
            return {"audio": base64.b64encode(path.read_bytes()).decode("ascii")}
        if action not in ("voices", "say", "job", "list", "revoice", "transcribe_sample", "save_sample"):
            raise ValueError("Нет такого действия")
        fields = ("action", "text", "voice", "engine", "sample", "source", "source_name",
                  "sample_text", "sample_name", "name", "job", "mood")
        return self.voice_studio({k: data[k] for k in fields if k in data})
