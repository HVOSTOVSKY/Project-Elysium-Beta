"""Store drawing techniques Eliza learned from Civitai examples."""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

FILE = "techniques.json"
LIMIT = 300
_WORD = re.compile(r"[a-zа-яё]{4,}", re.I)
_LOCK = threading.Lock()

def family(base: str) -> str:
    """Map a registry base such as MOSS Image to its family name."""
    low = str(base or "").lower()
    for key in ("moss", "krea", "anima", "qwen", "flux", "illustrious", "pony", "sdxl"):
        if key in low:
            return key
    return low.split()[0] if low else ""

class Techniques:
    def __init__(self, root: Path):
        self.path = Path(root) / FILE

    def all(self) -> list[dict]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        except (OSError, ValueError):
            return []
        return [c for c in data if isinstance(c, dict)] if isinstance(data, list) else []

    def _write(self, cards: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(cards[-LIMIT:], ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    def seen(self) -> set[str]:
        """List sources already studied to avoid repeating an example."""
        return {str(c.get("source") or "") for c in self.all()}

    def add(self, card: dict) -> dict:
        """Record a new technique only when the card includes an explanation."""
        technique = " ".join(str(card.get("technique") or "").split())[:120]
        how = " ".join(str(card.get("how") or "").split())[:500]
        if not technique or not how:
            raise ValueError("в карточке нет приёма или объяснения")
        clean: dict[str, object] = {
            "id": f"t{int(time.time() * 1000)}",
            "at": time.time(),
            "base": str(card.get("base") or ""),
            "model": str(card.get("model") or ""),
            "technique": technique,
            "how": how,
            "example": " ".join(str(card.get("example") or "").split())[:400],
            "when": " ".join(str(card.get("when") or "").split())[:200],
            "source": str(card.get("source") or ""),
            "numbers": card.get("numbers") if isinstance(card.get("numbers"), dict) else {},
            "tries": [], "used": 0, "used_at": 0.0,
        }
        with _LOCK:
            cards = self.all()
            cards.append(clean)
            self._write(cards)
        return clean

    def tried(self, card_id: str, path: str, score: int, note: str) -> bool:
        """Record a trial image, a score from 1 to 5 and the reason for it."""
        with _LOCK:
            cards = self.all()
            for card in cards:
                if card.get("id") == card_id:
                    card.setdefault("tries", []).append({
                        "at": time.time(), "path": path,
                        "score": max(1, min(5, int(score or 0) or 1)),
                        "note": " ".join(str(note or "").split())[:300]})
                    self._write(cards)
                    return True
        return False

    @staticmethod
    def worth(card: dict) -> float:
        """Return the average trial score or the neutral value of 3 before any trials."""
        tries = [int(t.get("score") or 0) for t in card.get("tries") or [] if t.get("score")]
        return sum(tries) / len(tries) if tries else 3.0

    def pick(self, base: str, text: str, n: int = 2) -> list[dict]:

        fam = family(base)
        words = {w.lower() for w in _WORD.findall(text or "")}
        scored = []
        for card in self.all():
            if fam and family(card.get("base", "")) != fam:
                continue
            worth = self.worth(card)
            if worth < 2.5:
                continue
            own = {w.lower() for w in _WORD.findall(
                f"{card.get('when', '')} {card.get('technique', '')} {card.get('example', '')}")}
            overlap = len(words & own)

            scored.append((overlap * 2 + worth - min(int(card.get("used") or 0), 10) * 0.1, card))
        scored.sort(key=lambda x: -x[0])
        return [c for _, c in scored[:n]]

    def mark_used(self, ids: list[str]) -> None:
        if not ids:
            return
        with _LOCK:
            cards = self.all()
            for card in cards:
                if card.get("id") in ids:
                    card["used"] = int(card.get("used") or 0) + 1
                    card["used_at"] = time.time()
            self._write(cards)

    @staticmethod
    def lines(cards: list[dict]) -> str:
        """Format one short prompt suggestion per technique."""
        return "\n".join(
            f"- {c['technique']}: {c['how']}" + (f" Example: {c['example']}" if c.get("example") else "")
            for c in cards)
