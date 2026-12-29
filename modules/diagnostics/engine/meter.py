"""Record model request measurements and assessments."""

from __future__ import annotations

import sqlite3
import statistics
import time
from dataclasses import dataclass
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS engine_runs (
    id          INTEGER PRIMARY KEY,
    at          REAL NOT NULL,
    model       TEXT NOT NULL,
    preset      TEXT NOT NULL DEFAULT '',
    spec        TEXT NOT NULL DEFAULT '',
    prompt_n    INTEGER,
    cache_n     INTEGER,
    prompt_ms   REAL,
    predicted_n INTEGER,
    predicted_ms REAL,
    draft_n     INTEGER,
    draft_ok    INTEGER,
    wall        REAL
);
CREATE INDEX IF NOT EXISTS engine_runs_by_model ON engine_runs(model, at DESC);
CREATE TABLE IF NOT EXISTS engine_verdicts (
    model    TEXT NOT NULL,
    feature  TEXT NOT NULL,
    verdict  TEXT NOT NULL,
    reason   TEXT NOT NULL DEFAULT '',
    at       REAL NOT NULL,
    PRIMARY KEY (model, feature)
);
"""

KEEP = 5000
WINDOW = 7 * 86400

MIN_ACCEPT = 0.20
MIN_DRAFTED = 400

MIN_TOKENS = 32
MIN_RUNS = 3

LONG_CTX = 8000

def model_key(gguf: str | Path) -> str:
    p = Path(gguf).expanduser()
    try:
        return f"{p.name}:{p.stat().st_size}"
    except OSError:
        return p.name

def _num(value) -> float | None:
    return float(value) if isinstance(value, int | float) else None

def record(db: sqlite3.Connection, model: str, timings: dict, *,
           preset: str = "", spec: str = "", wall: float = 0.0) -> None:
    t = timings or {}
    drafted = _num(t.get("draft_n"))
    db.execute(
        "INSERT INTO engine_runs(at,model,preset,spec,prompt_n,cache_n,"
        "prompt_ms,predicted_n,predicted_ms,draft_n,draft_ok,wall) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (time.time(), model, preset,

         spec if drafted is not None else "",
         _num(t.get("prompt_n")), _num(t.get("cache_n")),
         _num(t.get("prompt_ms")), _num(t.get("predicted_n")),
         _num(t.get("predicted_ms")), drafted,
         _num(t.get("draft_n_accepted")), round(wall, 2)))
    db.execute("DELETE FROM engine_runs WHERE id <= "
               "(SELECT MAX(id) FROM engine_runs) - ?", (KEEP,))
    db.commit()

def verdict_of(db: sqlite3.Connection, model: str, feature: str) -> str:
    row = db.execute("SELECT verdict FROM engine_verdicts WHERE model=? "
                     "AND feature=?", (model, feature)).fetchone()
    return str(row[0]) if row else ""

def set_verdict(db: sqlite3.Connection, model: str, feature: str,
                verdict: str, reason: str) -> None:
    db.execute("INSERT INTO engine_verdicts(model,feature,verdict,reason,at) "
               "VALUES(?,?,?,?,?) ON CONFLICT(model,feature) DO UPDATE SET "
               "verdict=excluded.verdict, reason=excluded.reason, "
               "at=excluded.at", (model, feature, verdict, reason, time.time()))
    db.commit()

def reset(db: sqlite3.Connection, model: str = "") -> int:
    cur = (db.execute("DELETE FROM engine_verdicts WHERE model=?", (model,))
           if model else db.execute("DELETE FROM engine_verdicts"))
    db.commit()
    return cur.rowcount

def twin_of(model: str) -> str:

    name = model.split(":", 1)[0]
    return name.replace("-MTP.gguf", ".gguf") if name.endswith("-MTP.gguf") else ""

def _runs(db: sqlite3.Connection, model: str, spec: bool,
          twin: bool = False) -> list[tuple[float, bool]]:
    """Infer throughput and long-context behavior from measurements."""
    where = "model LIKE ?" if twin else "model=?"
    key = f"{model}:%" if twin else model
    rows = db.execute(
        "SELECT predicted_n, predicted_ms, COALESCE(prompt_n,0)+COALESCE(cache_n,0) "
        f"FROM engine_runs WHERE {where} AND at>? AND predicted_n>=? AND "
        "predicted_ms>0 AND " + ("spec<>''" if spec else "spec=''"),
        (key, time.time() - WINDOW, MIN_TOKENS)).fetchall()
    return [(n / (ms / 1000), ctx >= LONG_CTX) for n, ms, ctx in rows]

def _speeds(db: sqlite3.Connection, model: str, spec: bool) -> list[float]:
    return [tps for tps, _long in _runs(db, model, spec)]

def compare(db: sqlite3.Connection, model: str):

    with_spec = _runs(db, model, True)
    if not with_spec:
        return None
    twin = twin_of(model)
    without = _runs(db, model, False) + (_runs(db, twin, False, twin=True)
                                         if twin else [])
    long = sum(1 for _t, is_long in with_spec if is_long) * 2 >= len(with_spec)
    fast = [t for t, is_long in with_spec if is_long == long]
    base = [t for t, is_long in without if is_long == long]
    if not fast or not base:
        return None
    return (long, statistics.median(fast), statistics.median(base),
            len(fast), len(base))

def judge_spec(db: sqlite3.Connection, model: str) -> tuple[str, str]:

    drafted, accepted = db.execute(
        "SELECT COALESCE(SUM(draft_n),0), COALESCE(SUM(draft_ok),0) FROM "
        "engine_runs WHERE model=? AND at>? AND spec<>''",
        (model, time.time() - WINDOW)).fetchone()
    if drafted >= MIN_DRAFTED and accepted / drafted < MIN_ACCEPT:
        return "off", (f"угадано {accepted / drafted:.0%} из "
                       f"{int(drafted)} токенов — проверка съедает больше, "
                       f"чем экономит")
    pair = compare(db, model)
    if pair and pair[3] >= MIN_RUNS and pair[4] >= MIN_RUNS:
        long, fast, base = pair[0], pair[1], pair[2]
        where = "на длинном контексте" if long else "на коротком контексте"

        if fast <= base * 1.05:
            return "off", (f"{where} со спекуляцией {fast:.2f} ток/с, без "
                           f"неё {base:.2f} — не быстрее")
        return "on", f"{where} со спекуляцией {fast:.2f} ток/с против {base:.2f}"
    return "", ""

@dataclass
class Summary:
    runs: int = 0
    gen_tps: float | None = None
    prompt_tps: float | None = None
    cache_share: float | None = None
    accept: float | None = None
    spec_tps: float | None = None
    plain_tps: float | None = None
    long_ctx: bool = False

def summary(db: sqlite3.Connection, model: str,
            since: float | None = None) -> Summary:
    since = time.time() - WINDOW if since is None else since
    rows = db.execute(
        "SELECT prompt_n,cache_n,prompt_ms,predicted_n,predicted_ms,"
        "draft_n,draft_ok,spec FROM engine_runs WHERE model=? AND at>?",
        (model, since)).fetchall()
    out = Summary(runs=len(rows))
    gen = [pn / (pm / 1000) for _, _, _, pn, pm, _, _, _ in rows
           if pn and pn >= MIN_TOKENS and pm]
    read = [n / (ms / 1000) for n, _, ms, _, _, _, _, _ in rows
            if n and n >= 256 and ms]
    fresh = sum(r[0] or 0 for r in rows)
    cached = sum(r[1] or 0 for r in rows)
    drafted = sum(r[5] or 0 for r in rows)
    ok = sum(r[6] or 0 for r in rows)
    out.gen_tps = statistics.median(gen) if gen else None
    out.prompt_tps = statistics.median(read) if read else None
    out.cache_share = cached / (cached + fresh) if cached + fresh else None
    out.accept = ok / drafted if drafted else None
    pair = compare(db, model)
    if pair:
        out.spec_tps, out.plain_tps, out.long_ctx = pair[1], pair[2], pair[0]
    return out
