"""Extend layered recall with graph traversal and time filters."""
from __future__ import annotations

import time

from ely.core.panel_history import visible_text
from ely.core.store import GAME_MARK, MESSAGE_SCOPE_SQL
from ely.core.temporal import asks_about_contact, date_label

from .core import SHARED_SCOPE, normalize_name

TEMPORAL = ("раньше", "ранее", "было", "стало", "стал ", "стала ",
            "сменил", "сменила", "прежн", "история", "до этого",
            "вчера", "прошл", "теперь ли")

def _when(stamp: float) -> str:
    return time.strftime("%d.%m.%y", time.localtime(stamp)) if stamp else "?"

def named_entities(query: str, core, scope: str) -> list[int]:

    low = normalize_name(query)
    if not low:
        return []
    out = []
    for row in core.db.execute(
            "SELECT id, name, aliases FROM entities WHERE scope IN (?,?)",
            (scope, SHARED_SCOPE)):
        names = [row[1]] + [a for a in (row[2] or "").split("|") if a]
        for name in names:
            want = normalize_name(name)
            if want and len(want) >= 3 and want in low:
                out.append(int(row[0]))
                break
    return out

def graph_hop(seeds: list[int], *, core, limit: int = 6,
              depth: int = 1) -> list[dict]:

    seen: set[tuple] = set()
    edges: list[dict] = []
    for eid in list(dict.fromkeys(seeds))[:4]:
        for row in core.links(eid, depth=depth):
            triple = (row["subject"], row["predicate"], row["object"])
            if triple in seen:
                continue
            seen.add(triple)
            edges.append(row)
            if len(edges) >= limit:
                return edges
    return edges

RECENT_QUESTION = ("последней реплики", "последнего сообщения", "недавно говорили",
                   "о чём мы", "о чем мы", "на чём остановились", "на чем остановились")

def recent_lines(query: str, db, scope: str, limit: int = 6) -> str:
    """Retrieve recent turns for questions about the conversation itself."""
    if limit <= 0 or not (asks_about_contact(query or "") or
                          any(mark in (query or "").lower() for mark in RECENT_QUESTION)):
        return ""
    rows = db.execute(
        "SELECT m.role, m.content, m.ts, m.payload FROM messages m JOIN sessions s ON s.id=m.session_id "
        f"WHERE {MESSAGE_SCOPE_SQL}=? AND m.role IN ('user','assistant') "
        "AND instr(m.session_id, ?) = 0 "
        "AND m.content NOT LIKE '[Служебно%' AND m.content NOT LIKE '[%ответа не было]' "
        "ORDER BY m.ts DESC, m.id DESC LIMIT ?", (scope, GAME_MARK, max(80, limit))).fetchall()
    lines = []
    now = time.time()
    first = True
    for role, content, stamp, raw in rows:
        if text := visible_text(role, content, raw):
            if first and role == "user" and stamp and 0 <= now - stamp < 900 and asks_about_contact(text):
                first = False
                continue
            first = False
            lines.append(f"  [{date_label(stamp, now)}; {role}] {text[:260]}")
            if len(lines) >= limit:
                break
    return "Последние реплики:\n" + "\n".join(reversed(lines)) if lines else ""

def temporal_lines(query: str, seeds: list[int], *, core,
                   limit: int = 6) -> list[str]:

    low = (query or "").lower()
    if not any(mark in low for mark in TEMPORAL):
        return []
    lines: list[str] = []
    for eid in list(dict.fromkeys(seeds))[:3]:
        for slot, rows in core.changed_slots(eid):
            chain = " → ".join(
                f"{r['value'][:60]} ({_when(r['since'])}"
                + (f"–{_when(r['until'])}" if r["until"] else "") + ")"
                for r in reversed(rows))
            lines.append(f"{slot}: {chain}")
            if len(lines) >= limit:
                return lines
    return lines
