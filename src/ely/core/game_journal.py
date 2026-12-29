"""Read the two GameSmith journals together without copying player data."""

import os
import sqlite3
from pathlib import Path
from typing import NamedTuple


class Records(NamedTuple):
    notes: str
    sessions: str


def session_state(state, monitor):
    """Do not treat abandoned launch records as live play time."""
    if state not in ("starting", "running") or monitor == os.getpid():
        return state
    if not isinstance(monitor, int) or monitor <= 0:
        return "interrupted"
    try:
        args = Path(f"/proc/{monitor}/cmdline").read_bytes().split(b"\x00")
    except OSError:
        return "interrupted"
    return state if args[1:3] == [b"-m", b"gamesmith.sessions"] else "interrupted"


def _launcher(schema, root="root", where=""):
    return Records(
        f"SELECT id, {root} AS root, name, session_id, created, text FROM {schema}.progress {where}",
        f"""SELECT id, {root} AS root, name, engine, runner, started, finished, exit_code,
                   log, CASE WHEN state IN ('starting','running') THEN session_state(state, monitor)
                             ELSE state END AS state, monitor FROM {schema}.sessions {where}""",
    )


def _steam(schema, root="game", where=""):
    return Records(
        f"""SELECT -rowid AS id, {root} AS root, steam_title(game) AS name,
                   NULL AS session_id, created, text FROM {schema}.journal {where}""",
        f"""SELECT -rowid AS id, {root} AS root, steam_title(game) AS name,
                   '' AS engine, 'steam' AS runner, started, updated AS finished,
                   NULL AS exit_code, '' AS log, state, NULL AS monitor FROM {schema}.play {where}""",
    )


def records(db, peer: Path | None, games, *, launcher):
    """Map a validated installed Steam ID to exactly one folder in this profile."""
    roots = {}
    titles = {}
    for key, folder, title in games:
        titles[key] = title
        if folder:
            roots[key] = str(folder)
    db.create_function("steam_title", 1, titles.get)
    db.create_function("session_state", 2, session_state)
    own = _launcher("main") if launcher else _steam("main")
    if not roots or peer is None or peer.is_symlink() or not peer.is_file():
        return own
    db.execute("ATTACH DATABASE ? AS sibling", (peer.absolute().as_uri() + "?mode=ro",))
    tables = {
        row[0]
        for row in db.execute(
            "SELECT name FROM sibling.sqlite_master WHERE type='table'"
        )
    }
    if launcher:
        if not {"play", "journal"} <= tables:
            return own
        db.create_function("installation", 1, roots.get)
        other = _steam(
            "sibling", "installation(game)", "WHERE installation(game) IS NOT NULL"
        )
    else:
        if not {"sessions", "progress"} <= tables:
            return own
        if not any(
            row[1] == "monitor"
            for row in db.execute("PRAGMA sibling.table_info(sessions)")
        ):
            return own
        ids = {root: key for key, root in roots.items()}
        db.create_function("steam_key", 1, ids.get)
        other = _launcher(
            "sibling", "steam_key(root)", "WHERE steam_key(root) IS NOT NULL"
        )
    return Records(*(f"{a} UNION ALL {b}" for a, b in zip(own, other, strict=True)))


def latest_notes(data: Records):
    return f"""
        SELECT root, name, total, created, text FROM (
            SELECT root, name, text, created, count(*) OVER (PARTITION BY root) AS total,
                   row_number() OVER (PARTITION BY root ORDER BY created DESC, abs(id) DESC, id DESC) AS pos
            FROM ({data.notes})
        ) WHERE pos=1
    """


def summaries(db: sqlite3.Connection, data: Records):
    """Aggregate all completed runs and return only the newest note per installation."""
    rows = {}
    for root, count, compact, seconds, last in db.execute(f"""
        SELECT root, count(*), sum(id < 0),
               sum(CASE WHEN state='ended' OR id < 0 THEN max(0, finished-started) ELSE 0 END),
               max(started)
        FROM ({data.sessions}) WHERE state IN ('running', 'ended') GROUP BY root
    """):
        rows[root] = {
            "launches": count,
            "compact": compact,
            "seconds": seconds or 0,
            "last": last,
        }
    for root, _, count, _, text in db.execute(latest_notes(data)):
        rows.setdefault(root, {}).update(notes=count, last_note=text)
    return rows
