"""Record daily reflections and Eliza's intentions."""
from __future__ import annotations

import json
import logging
import math
import re
import time
from collections import deque
from collections.abc import Generator
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path

from ely.core.store import GAME_MARK

from .activity import owner_messages

_log = logging.getLogger("ely.will.diary")

DIARY = (
    "[Служебно: Write a private evening diary entry in your own voice. Today's material:\n"
    '{material}\n\nUse four to seven first-person sentences on events, feelings, insights or '
    'outstanding questions. Stay within the evidence. Do not call tools. Add a separate line '
    '“Завтра хочу: ” with one or two personal intentions separated by a semicolon, such as a '
    'research topic, an experiment or a question. End with “Во мне: ” and one complete sentence'
    ' about an enduring preference, decision or conviction of your own, never about the owner. '
    'Use “Во мне: —” if none emerged.]'
)
_FIELD = re.compile(
    r"\s*(?:[-•*]\s+)?\*{0,2}\s*(?:(во\s+мне)|завтра\s+хочу)"
    r"\s*\*{0,2}\s*[:—-]\*{0,2}\s*(.*)", re.I,
)

INTENT = "намерение:"
LOG_KEEP = 60

EVENING = (23, 4)

def diary_day(now: float) -> str | None:
    """Return the date for this evening's entry, or None outside the window."""
    t = datetime.fromtimestamp(now)
    if t.hour >= EVENING[0]:
        return t.strftime("%Y-%m-%d")
    if t.hour < EVENING[1]:
        return (t - timedelta(days=1)).strftime("%Y-%m-%d")
    return None

def day_bounds(day: str) -> tuple[float, float]:
    start = datetime.strptime(day, "%Y-%m-%d")
    return start.timestamp(), (start + timedelta(days=1)).timestamp()

def _fields(text: str) -> tuple[str, list[str], list[str]]:
    """Only the line containing a label can supply its value."""
    body: list[str] = []
    plans: list[str] = []
    traits: list[str] = []
    for line in str(text or "").splitlines(keepends=True):
        match = _FIELD.fullmatch(line.rstrip("\r\n"))
        if not match:
            body.append(line)
            continue
        value = match[2].strip(' \t.«»"*')
        if value.casefold() in ("", "-", "—", "–", "нет", "ничего"):
            continue
        if match[1]:
            traits.append(value)
        else:
            for part in value.split(";"):
                plan = part.strip(' \t.«»"*')
                if len(plan.split()) >= 2 and plan not in plans and len(plans) < 2:
                    plans.append(plan)
    return "".join(body).strip(), plans, traits


def trait_of(text: str) -> str:
    """A diary entry can propose one unambiguous disposition."""
    _, _, traits = _fields(text)
    if len({trait.casefold() for trait in traits}) != 1:
        return ""
    return traits[0][:240]


def parse(text: str) -> tuple[str, list[str]]:
    """Separate the journal entry and intentions from the trait line."""
    body, plans, _ = _fields(text)
    return body, plans


def log_decision(mood: dict, what: str, why: str, now: float | None = None) -> None:
    """Log a voluntary action and its reason without retelling the conversation."""
    log = mood.setdefault("log", [])
    log.append({"at": now or time.time(), "what": what, "why": why})
    del log[:-LOG_KEEP]

class Diary:
    def __init__(self, home: Path) -> None:
        self.path = Path(home) / "diary.jsonl"

    def _rows(self) -> Generator[dict, None, None]:
        """Decode each physical JSONL row independently, preserving Unicode in prose."""
        try:
            with self.path.open("rb") as stream:
                for line in stream:
                    try:
                        row = json.loads(line.decode("utf-8"))
                        if not isinstance(row, dict):
                            continue
                        day, text = row.get("day"), row.get("text")
                        if not isinstance(day, str) or date.fromisoformat(day).isoformat() != day:
                            continue
                        if not isinstance(text, str) or not text.strip():
                            continue
                        if not math.isfinite(float(row.get("at") or 0)):
                            continue
                        # The panel serializes the whole row, including optional fields.
                        json.dumps(row, ensure_ascii=False, allow_nan=False).encode("utf-8")
                    except (ValueError, TypeError, OverflowError, RecursionError):
                        continue
                    yield row
        except FileNotFoundError:
            return
        except OSError as fault:
            _log.warning("Cannot read diary: %s", fault)

    def entries(self, limit: int = 30) -> list[dict]:
        if limit <= 0:
            return []
        return list(reversed(deque(self._rows(), maxlen=limit)))

    def written(self, day: str) -> bool:
        with closing(self._rows()) as rows:
            return any(row["day"] == day for row in rows)

    def last(self) -> dict | None:
        got = self.entries(limit=1)
        return got[0] if got else None

    def record(self, day: str, text: str, wants: list[str], mood: str = "") -> dict:
        item = {"day": day, "at": time.time(), "text": text, "wants": wants, "mood": mood}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(item, ensure_ascii=False, allow_nan=False).encode("utf-8") + b"\n"
        with self.path.open("a+b") as stream:
            # Never splice a new entry onto a partial line from an interrupted write.
            if stream.seek(0, 2):
                stream.seek(-1, 2)
                if stream.read(1) != b"\n":
                    line = b"\n" + line
            stream.write(line)
        return item

def campaign_totals(store, owner_scopes, start, end):
    if not owner_scopes or not store.db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='gm_activity'"
    ).fetchone():
        return []
    marks = ",".join("?" for _ in owner_scopes)
    # Count turns from the ledger even when a save no longer has a readable title.
    # SQLite can accept invalid UTF-8 in a JSON string, so decode labels per row.
    rows = store.db.execute(
        f"""SELECT c.campaign, COUNT(*),
                   CAST(CASE WHEN json_valid(c.world) THEN COALESCE(
                       CASE WHEN json_type(c.world, '$.title') = 'text'
                            THEN NULLIF(TRIM(json_extract(c.world, '$.title')), '') END,
                       CASE WHEN json_type(c.world, '$.world') = 'text'
                            THEN json_extract(c.world, '$.world') END
                   ) END AS BLOB)
            FROM gm_activity a JOIN gm_campaign c USING(scope, campaign)
            WHERE a.scope IN ({marks}) AND a.ts >= ? AND a.ts < ?
            GROUP BY a.scope, a.campaign ORDER BY MAX(a.ts) DESC LIMIT 4""",
        (*owner_scopes, start, end),
    ).fetchall()
    totals = []
    for key, count, raw in rows:
        try:
            title = raw.decode("utf-8").strip() if raw else ""
        except UnicodeDecodeError:
            title = ""
        totals.append((title or key, count))
    return totals


def material(store, mood: dict, day: str, owner_scopes: list[str], lab=None,
             pulse_notes: list | None = None, snap: dict | None = None,
             shared_panel: str | None = None) -> str:

    start, end = day_bounds(day)
    lines: list[str] = []
    from .creative import DOMAINS, advance
    recent = advance(mood.get("creative"), end)["recent"]
    for row in [x for x in recent if start <= x["at"] < end][-5:]:
        status = "результат проверен" if row["status"] == "validated" else "не вышло, обдумать причину"
        lines.append(f"Своя работа · {DOMAINS[row['domain']][0]} «{row['title']}» — {status}")
    marks = ",".join("?" for _ in owner_scopes) or "NULL"
    game = f"%{GAME_MARK}%"
    eps = store.db.execute(
        f"SELECT title FROM episodes WHERE created >= ? AND created < ? AND scope IN ({marks}) "
        "AND session_id NOT LIKE ? ORDER BY created LIMIT 6",
        (start, end, *owner_scopes, game)).fetchall()
    if eps:
        lines.append("Разговоры: " + "; ".join(str(r[0])[:90] for r in eps[:6]))
    source, args = owner_messages(owner_scopes, shared_panel)
    total, turns = store.db.execute(
        "SELECT COUNT(*), COUNT(CASE WHEN m.session_id LIKE ? THEN 1 END) "
        f"FROM {source} AND m.role='user' AND m.ts >= ? AND m.ts < ? "
        "AND m.content NOT LIKE '[%'",
        (game, *args, start, end)).fetchone()
    lines.append(f"Хозяин писал тебе {total - turns} раз")
    if turns:
        ending = "ходов"
        if not 11 <= turns % 100 <= 14:
            if turns % 10 == 1:
                ending = "ход"
            elif 2 <= turns % 10 <= 4:
                ending = "хода"
        lines.append(f"Вы играли вместе — {turns} {ending}")

    games = [f"«{str(title)[:90]}» · {turns}" for title,turns in campaign_totals(store, owner_scopes,start,end)]
    if games:
        lines.append("Совместные партии и число ходов · " + ", ".join(games))
    mine = [e for e in mood.get("log") or [] if start <= float(e.get("at") or 0) < end]
    if mine:
        lines.append("Сама решила: " + "; ".join(f"{e['what']} ({e['why']})" for e in mine[-8:]))
    notes = [n["text"] for n in mood.get("notes") or [] if start <= float(n.get("at") or 0) < end]
    if notes:
        lines.append("Узнала и попробовала: " + " | ".join(n[:160] for n in notes[-4:]))
    if lab is not None:
        exps = [e for e in lab.experiments() if start <= float(e.get("at") or 0) < end]
        if exps:
            lines.append("Опыты: " + "; ".join(f"{e['title']} — {'вышло' if e.get('ok') else 'не вышло'}"
                                               for e in exps[:3]))
    if pulse_notes:
        lines.append("В его коде: " + "; ".join(str(n)[:120] for n in pulse_notes[:3]))
    if snap and (snap.get("description") or snap.get("emotion")):
        lines.append(f"Настроение к вечеру: {snap.get('description') or snap.get('emotion')}")
    return "\n".join(f"— {line}" for line in lines if line)
