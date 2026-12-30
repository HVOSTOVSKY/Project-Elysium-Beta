"""Collect memorable conversations in the memory garden."""
from __future__ import annotations

import hashlib
import random
import re
from typing import TYPE_CHECKING, Any

from ely.core.personal import owner_scopes

_TONES = (
    (r"радост|весел|счаст|смех|восторг|празд", 42),
    (r"тепл|нежн|забот|благодар|уют|близост|ласк", 335),
    (r"увлеч|вдохнов|азарт|интерес|любопыт|открыт|наход", 275),
    (r"спокой|тих|умиротвор|мягк|ровн", 205),
    (r"устал|груст|тоск|тревож|обид|напряж|раздраж", 245),
    (r"игр|шут|дурач|флирт|кокет", 315),
    (r"гордост|успех|получил|сделал|победа|готов", 48),
)
_SENT = {"positive": 1.0, "neutral": .45, "negative": .15}

def _seed(*parts: Any) -> int:
    digest = hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()
    return int(digest[:8], 16)

def palette(text: str, sentiment: str, seed: int) -> list[str]:
    """Choose a hue from the words and two adjacent hues on the color wheel."""
    low = (text or "").lower()
    hues = [h for pat, h in _TONES if re.search(pat, low)][:2]
    rnd = random.Random(seed)
    base = hues[0] if hues else 250 + rnd.randint(-45, 45)
    second = hues[1] if len(hues) > 1 else (base + rnd.choice((-40, 35, 60))) % 360
    warm = _SENT.get(sentiment or "", .45)
    sat, light = 45 + int(35 * warm), 52 + int(14 * warm)
    return [f"hsl({base % 360},{sat}%,{light}%)", f"hsl({second % 360},{sat - 8}%,{light - 12}%)",
            f"hsl({(base + 25) % 360},{max(30, sat - 20)}%,{min(92, light + 24)}%)"]

_NO_SUMMARY = ("(модель была недоступна", "выжимка не сделана")
_SMOKE = re.compile(r"^(проверка (работы|связи)( через файл)?|тестовая проверка связи)\.?$", re.I)

def is_litter(row: dict) -> bool:
    summary = str(row.get("summary") or "").strip().lower()
    title = str(row.get("title") or "").strip()
    if any(mark in summary for mark in _NO_SUMMARY) or "ely-smoke" in summary:
        return True
    return bool(_SMOKE.match(title))

def moment(row: dict) -> dict:
    """Represent a memory episode as a garden flower."""
    text = " ".join(str(row.get(k) or "") for k in ("title", "summary", "why", "mood"))
    seed = _seed(row.get("id"), row.get("created"))
    sentiment = str(row.get("sentiment") or "neutral")
    return {
        "id": int(row.get("id") or 0), "at": float(row.get("created") or 0),
        "scope": str(row.get("scope") or ""), "title": str(row.get("title") or "").strip(),
        "summary": str(row.get("summary") or "").strip(), "why": str(row.get("why") or "").strip(),
        "mood": str(row.get("mood") or "").strip(), "sentiment": sentiment,
        "turns": int(row.get("turns") or 0), "seed": seed,
        "colors": palette(text, sentiment, seed),

        "warmth": round(_SENT.get(sentiment, .45) * (1.15 if row.get("why") else 1.0), 2),
    }

class GardenMixin:
    """Build the desktop garden from the owner’s connected conversations."""

    app: Any
    role: str

    if TYPE_CHECKING:
        def owner_scope(self) -> str: ...
        def shared_destination(self, scope: str, *, epoch: str | None = None) -> Any: ...

    def owner_scopes(self) -> list[str]:
        return sorted(owner_scopes(self.app))

    def garden(self) -> dict:
        if self.role != "admin":
            return {"moments": [], "count": 0}
        scopes = self.owner_scopes()
        conversation = self.owner_scope()
        if conversation.startswith("tg:") and self.shared_destination(conversation):
            scopes.append(conversation)
        marks = ",".join("?" * len(scopes))
        rows = self.app.store.db.execute(
            f"SELECT id, scope, title, summary, sentiment, outcome, turns, created, why, mood "
            f"FROM episodes WHERE scope IN ({marks}) AND sentiment<>'negative' "
            f"ORDER BY created DESC LIMIT 240", scopes).fetchall()
        flowers = [moment(dict(r)) for r in rows if not is_litter(dict(r))]
        return {"moments": flowers, "count": len(flowers)}
