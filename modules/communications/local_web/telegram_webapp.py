"""Verify Telegram WebApp initData and filter guest access."""
from __future__ import annotations

import hashlib
import hmac
import json
import time
import urllib.parse


class InitDataError(ValueError):
    pass

def verify_init_data(raw: str, token: str, *, now: float | None = None,
                     max_age: int = 86400) -> dict:
    """Verify the Telegram signature and return the original user data."""
    if not raw or not token:
        raise InitDataError("нет initData или токена бота")
    pairs = dict(urllib.parse.parse_qsl(raw, keep_blank_values=True,
                                       strict_parsing=True))
    supplied = pairs.pop("hash", "")
    if len(supplied) != 64:
        raise InitDataError("нет подписи initData")
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()

    def signed(fields: dict) -> bool:
        check = "\n".join(f"{key}={fields[key]}" for key in sorted(fields))
        expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, supplied)

    plain = {k: v for k, v in pairs.items() if k != "signature"}
    if not (signed(pairs) or ("signature" in pairs and signed(plain))):
        raise InitDataError("неверная подпись initData")
    pairs = plain
    try:
        auth_date = int(pairs["auth_date"])
        user = json.loads(pairs["user"])
        user_id = int(user["id"])
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
        raise InitDataError("initData не содержит пользователя") from error
    current = time.time() if now is None else now
    if auth_date > current + 60 or current - auth_date > max_age:
        raise InitDataError("initData устарел")
    return {**pairs, "user": {**user, "id": user_id}, "auth_date": auth_date}

def trim_guest(auth: dict, state: dict) -> dict:

    if auth.get("role") == "admin":
        return state
    system = {k: v for k, v in state["system"].items() if k not in ("queue", "sessions")}
    state["system"] = {**system, "profile": ""}
    state["profiles"] = []
    state["settings"] = [row for row in state["settings"] if row.get("name") == "Роль"]
    return state
