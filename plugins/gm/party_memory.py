"""Dedicated game memory stores one isolated database per conversation and party."""

from __future__ import annotations

import hashlib
import sqlite3
import time
from pathlib import Path

SCHEMA = "\nCREATE TABLE IF NOT EXISTS claims (\n    id INTEGER PRIMARY KEY,\n    kind TEXT NOT NULL DEFAULT 'факт',\n    text TEXT NOT NULL,\n    source TEXT NOT NULL DEFAULT '',\n    at REAL NOT NULL DEFAULT 0\n);\nCREATE UNIQUE INDEX IF NOT EXISTS gm_mem_uniq ON claims(kind, text);\nCREATE TABLE IF NOT EXISTS meta (\n    key TEXT PRIMARY KEY,\n    value TEXT NOT NULL DEFAULT ''\n);\n"
MAX_CLAIM = 240
MAX_RECALL = 12


def identity(scope: str, campaign: str) -> str:
    return hashlib.sha256(
        (str(len(scope)) + ":" + scope + campaign).encode("utf8")
    ).hexdigest()


def connect(home: Path, party_key: str) -> sqlite3.Connection:
    folder = Path(home) / "gm_memory"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    if (
        folder.is_symlink()
        or len(party_key) != 64
        or any(c not in "0123456789abcdef" for c in party_key)
    ):
        raise ValueError("Invalid game memory path")
    path = folder / f"{party_key}.sqlite"
    if path.is_symlink():
        raise ValueError("Invalid game memory file")
    db = sqlite3.connect(path)
    try:
        db.row_factory = sqlite3.Row
        db.executescript(SCHEMA)
        with db:
            db.execute(
                "INSERT OR IGNORE INTO meta(key,value) VALUES('party_key',?)",
                (party_key,),
            )
            if (
                db.execute("SELECT value FROM meta WHERE key='party_key'").fetchone()[0]
                != party_key
            ):
                raise ValueError("Wrong campaign")
        return db
    except BaseException:
        db.close()
        raise


def remember(
    home: Path, party_key: str, text: str, *, kind: str = "факт", source: str = ""
) -> bool:
    return bool(remember_many(home, party_key, [(kind, text)], source))


def remember_many(
    home: Path, party_key: str, items: list[tuple[str, str]], source: str = ""
) -> int:
    rows = []
    for kind, text in items:
        text = " ".join((text or "").split())[:MAX_CLAIM]
        if text:
            rows.append(
                (
                    (kind or "").strip()[:40] or "факт",
                    text,
                    (source or "")[:80],
                    time.time(),
                )
            )
    if not rows:
        return 0
    db = connect(home, party_key)
    try:
        with db:
            return db.executemany(
                "INSERT OR IGNORE INTO claims(kind, text, source, at) VALUES(?,?,?,?)",
                rows,
            ).rowcount
    finally:
        db.close()


def recall(
    home: Path, party_key: str, limit: int = MAX_RECALL, kind: str = ""
) -> list[str]:
    if limit <= 0:
        return []
    db = connect(home, party_key)
    try:
        if kind:
            rows = db.execute(
                "SELECT text FROM claims WHERE kind=? ORDER BY id DESC LIMIT ?",
                (kind, limit),
            ).fetchall()
        else:
            rows = db.execute(
                "SELECT text FROM claims ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [str(r["text"]) for r in reversed(rows)]
    finally:
        db.close()


THOUGHTS_PER_NPC = 2
THOUGHT_TTL = 2400


def _known(text: str, known: list[str]) -> bool:
    from difflib import SequenceMatcher

    low = text.lower().removeprefix("факт:").strip()
    return any(
        low in k or k in low or SequenceMatcher(None, low, k).ratio() >= 0.75
        for k in known
    )


def for_prompt(
    home: Path,
    party_key: str,
    limit: int = 8,
    now: float | None = None,
    known: list[str] | None = None,
    live_cards: set[str] | None = None,
) -> str:
    if limit <= 0:
        return ""
    stamp = time.time() if now is None else float(now)
    db = connect(home, party_key)
    try:
        rows = db.execute(
            "SELECT text, kind, at FROM claims ORDER BY id DESC LIMIT ?", (limit * 4,)
        ).fetchall()
    finally:
        db.close()
    kept: list[str] = []
    per: dict[str, int] = {}
    cards: set[str] = set()
    facts = 0
    for row in rows:
        text = str(row["text"])
        kind = str(row["kind"] or "")
        head = text.split(":", 1)[0].strip().lower()
        if kind == "карточка":
            if head in cards:
                continue
            cards.add(head)
            if live_cards and head.lstrip("— ").strip() in live_cards:
                continue
        elif kind == "думает" or head.startswith("думает"):
            if stamp - float(row["at"] or 0) > THOUGHT_TTL:
                continue
            per[head] = per.get(head, 0) + 1
            if per[head] > THOUGHTS_PER_NPC:
                continue
        elif kind == "факт":
            facts += 1
            if known and _known(text, known):
                continue
        kept.append(text)
        if len(kept) >= limit:
            break
    kept.reverse()
    if not kept:
        return ""
    out = "ПАМЯТЬ ПАРТИИ (только этой игры, не путай с жизнью хозяина):\n" + "\n".join(
        f"  — {r}" for r in kept
    )
    if not facts:
        out += "\n  Если в этом ходу случилось важное для партии событие — закрепи его строкой «факт: …» в [ЗАПИСИ]."
    return out


def sync_notes(home, identity, notes):
    db = connect(home, identity)
    try:
        with db:
            current = [
                r[0]
                for r in db.execute(
                    "SELECT text FROM claims WHERE source='gm_note' ORDER BY id"
                )
            ]
            notes = list(dict.fromkeys(note[:MAX_CLAIM] for note in notes))
            if current == notes:
                return
            db.execute("DELETE FROM claims WHERE source='gm_note'")
            db.executemany(
                "INSERT OR IGNORE INTO claims(kind,text,source,at) VALUES('факт',?,'gm_note',?)",
                [(note[:MAX_CLAIM], time.time()) for note in notes],
            )
    finally:
        db.close()
