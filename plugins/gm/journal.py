"""Page older player-visible turns without growing the active world document."""

import json
from itertools import islice

from ely.core.scope import current_scope

from .saving import decode_world
from .timeline import public_event

PAGE_SIZE = 15
RECENT_TURNS = 60


def setup(db):
    db.execute("""CREATE TABLE IF NOT EXISTS gm_journal(
        scope TEXT NOT NULL, campaign TEXT NOT NULL, turn INTEGER NOT NULL,
        entry TEXT NOT NULL, PRIMARY KEY(scope,campaign,turn))""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS gm_clear_journal
        AFTER DELETE ON gm_campaign BEGIN
        DELETE FROM gm_journal WHERE scope=OLD.scope AND campaign=OLD.campaign;
        END""")


def save_overflow(db, key, before):
    rows = before["history"]
    if len(rows) < RECENT_TURNS:
        return
    for row in rows[: len(rows) - RECENT_TURNS + 1]:
        if row["action"] == "gm_note" and "minute" not in row:
            continue
        entry = {
            k: row[k] for k in ("turn", "action", "text", "actor", "minute") if k in row
        }
        if "resolved" in row:
            entry["spoken"] = True
        if type(entry.get("turn")) is int:
            db.execute(
                "INSERT OR REPLACE INTO gm_journal VALUES(?,?,?,?)",
                (
                    current_scope(),
                    key,
                    entry["turn"],
                    json.dumps(entry, ensure_ascii=False),
                ),
            )


def restore(db, key, state):
    # Undo puts the earlier entries back in the live window. The snapshot wins.
    cutoff = next((row["turn"] for row in state["history"] if "turn" in row), 0)
    db.execute(
        "DELETE FROM gm_journal WHERE scope=? AND campaign=? AND turn>=?",
        (current_scope(), key, cutoff),
    )


def _archive(db, scope, key, before):
    """Page by stored keys so a broken entry cannot move the cursor or hide older rows."""
    while True:
        batch = db.execute(
            """SELECT turn, CAST(entry AS BLOB) FROM gm_journal
               WHERE scope=? AND campaign=? AND turn>0 AND turn<? AND typeof(turn)='integer'
               ORDER BY turn DESC LIMIT ?""",
            (scope, key, before, PAGE_SIZE + 1),
        ).fetchall()
        for turn, raw in batch:
            before = turn
            try:
                row = json.loads(raw)
            except (ValueError, RecursionError):
                continue
            if (
                not isinstance(row, dict)
                or type(row.get("turn")) is not int
                or row["turn"] != turn
            ):
                continue
            if not all(isinstance(row.get(k), str) for k in ("action", "text")):
                continue
            if (
                not isinstance(row.get("actor", ""), str)
                or type(row.get("minute", 0)) is not int
            ):
                continue
            if row["action"] == "gm_note" and "minute" not in row:
                continue
            # Escaped lone surrogates survive JSON decoding but break UTF-8 responses.
            try:
                for field in ("action", "text", "actor"):
                    row.get(field, "").encode("utf-8")
            except UnicodeEncodeError:
                continue
            row.pop("caption", None)
            yield row
        if len(batch) <= PAGE_SIZE:
            return


def page(gm, key, before, revision):
    if (
        type(before) is not int
        or type(revision) is not int
        or not 0 < before <= revision + 1
        or not isinstance(key, str)
        or not key
    ):
        raise ValueError("invalid journal cursor")
    scope = current_scope()
    with gm.db.savepoint():
        saved = gm.db.execute(
            "SELECT revision,CAST(world AS BLOB) FROM gm_campaign WHERE scope=? AND campaign=?",
            (scope, key),
        ).fetchone()
        if not saved:
            return {"error": "missing"}
        if saved[0] != revision:
            return {"error": "stale"}
        _, world = decode_world(saved[1], revision)
        if world is None:
            return {"error": "invalid"}
        if world.get("mode") != "open":
            return {"error": "missing"}
        rows = [
            row
            for row in reversed(world["history"])
            if type(row.get("turn")) is int
            and row["turn"] < before
            and (row["action"] != "gm_note" or "minute" in row)
        ]
        if len(rows) <= PAGE_SIZE:
            cutoff = min(before, rows[-1]["turn"]) if rows else before
            older = _archive(gm.db, scope, key, cutoff)
            rows.extend(islice(older, PAGE_SIZE + 1 - len(rows)))
    labels = gm.lines["panel"]["timeline"]
    entries = []
    for row in rows[:PAGE_SIZE]:
        item = public_event(row, labels)
        entry = {
            k: item[k]
            for k in ("turn", "action", "caption", "text", "actor")
            if k in item
        }
        if row.get("spoken") or "resolved" in row:
            entry["spoken"] = True
        entries.append(entry)
    return {
        "revision": revision,
        "entries": entries,
        "before": entries[-1]["turn"] if len(rows) > PAGE_SIZE else 0,
    }
