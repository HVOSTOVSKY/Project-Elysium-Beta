"""Run game sessions in the Mini App."""

from __future__ import annotations

from pathlib import Path
from typing import Any


class TelegramGame:
    app: Any
    game_parties: Any
    _gm: Any
    game_state: Any
    game_history: Any
    game_journal: Any
    game_say: Any
    game_act: Any
    gm_start: Any
    _game_party: Any
    _imagine: Any
    _preview: Any

    def _play(self, auth, fn, *args, album=False):
        from ely.core.scope import reset_role, reset_scope, set_role, set_scope

        token = set_scope(f"telegram:{int(auth['user']['id'])}")
        owner = auth.get("owner") and auth.get("role") == "admin"
        role = set_role("admin" if album and owner else "guest")
        try:
            return fn(*args)
        finally:
            reset_role(role)
            reset_scope(token)

    def telegram_g_parties(self, auth, data):
        return self._play(auth, self.game_parties)

    def telegram_g_state(self, auth, data):
        key = data.get("party", "")
        result = self._play(auth, self.game_state, key, data.get("hero", ""), album=True)
        if "receipt" in data and "revision" in result:
            revision = self._play(auth, self._gm().move_revision, key, data["receipt"])
            if revision is not None and revision <= result["revision"]:
                result["move_revision"] = revision
        return result

    def telegram_g_history(self, auth, data):
        return self._play(
            auth, self.game_history, data.get("party", ""), int(data.get("after", 0))
        )

    def telegram_g_say(self, auth, data):
        return self._play(auth, self.game_say, data)

    def telegram_g_act(self, auth, data):
        album = data.get("action") in ("portrait", "scene_frame", "keyart", "keyart_draw")
        return self._play(auth, self.game_act, data, album=album)

    def telegram_g_start(self, auth, data):
        return self._play(auth, self.gm_start, data)

    def telegram_game(self, auth, only="", hero=""):
        return (
            self.telegram_g_state(auth, {"party": only, "hero": hero})
            if only
            else self.telegram_g_parties(auth, {})
        )

    def telegram_game_action(self, auth, data):
        if type(data.get("revision")) is not int:
            raise ValueError("revision required")
        if data.get("action") in ("say", "choice"):
            return self._play(
                auth,
                self.game_say,
                {
                    "text": data.get("text"),
                    **({"action": "choice"} if data.get("action") == "choice" else {}),
                    "hero": data.get("hero", ""),
                    "party": data.get("party"),
                    "revision": data["revision"],
                    **({"move_id": data["move_id"], "created": data.get("created")}
                       if "move_id" in data else {}),
                },
            )
        if data.get("action") == "mirror":
            raise ValueError("local control only")
        return self.telegram_g_act(auth, data)

    def telegram_picture(self, _auth: dict, data: dict) -> dict:

        name = Path(str(data.get("name") or "")).name
        plug = self._imagine()
        for folder in (plug._out(), plug._comfy_out()):
            if folder is not None and name and (folder / name).is_file():
                path = folder / name
                if path.is_symlink() or path.suffix.lower() not in {".png", ".webp", ".jpg", ".jpeg"}:
                    continue
                size = max(160, min(1280, int(data.get("size") or 720)))
                try:
                    return {"src": self._preview(path, size)}
                except ImportError as exc:
                    entry = self.app.registry.plugins.get("gm")
                    labels = entry.instance.lines["album"] if entry and entry.instance else {}
                    raise ValueError(labels.get("preview", "Image previews require Pillow.")) from exc
        raise ValueError("картинки нет")
