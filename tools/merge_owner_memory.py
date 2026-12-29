"""Move local panel memories to the first private owner of a legacy profile."""

from __future__ import annotations

import argparse
import sqlite3
import sys
import tomllib
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

if __package__ in (None, ""):
    root = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(root / "src"), str(root)]

from ely.core.personal import owner_chat_id, pinned_chat
from ely.paths import profile_home

HOME = profile_home()
TABLES = (
    "episodes",
    "scenes",
    "habit_candidates",
    "daily_items",
    "entities",
    "sessions",
    "facts",
    "fact_candidates",
)


def owner_scope(current=False) -> str:
    cfg = tomllib.loads((HOME / "ely.toml").read_text(encoding="utf-8"))
    section = cfg.get("telegram")
    if not isinstance(section, dict):
        return ""
    telegram = SimpleNamespace(tg=SimpleNamespace(**section))
    if current:
        return pinned_chat(telegram, "owner_work_chat") or ""
    owner = owner_chat_id(telegram)
    return f"tg:{owner}" if owner else ""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, nargs="?", default=HOME / "ely.db")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Roll back the transaction after counting rows",
    )
    parser.add_argument(
        "--current",
        action="store_true",
        help="Use the explicitly linked private work chat",
    )
    args = parser.parse_args()
    db_path = args.database
    try:
        target = owner_scope(args.current)
        if not target:
            print(
                "Check the first private administrator and the selected owner link.",
                file=sys.stderr,
            )
            return 1
        if db_path.expanduser().is_symlink():
            raise ValueError("Select the database directly")
        uri = db_path.expanduser().resolve(strict=True).as_uri() + "?mode=rw"
        with closing(sqlite3.connect(uri, uri=True)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            moved = 0
            for table in TABLES:
                cols = {r[1] for r in db.execute(f"PRAGMA table_info({table})")}
                if "scope" not in cols:
                    continue
                cur = db.execute(
                    f"UPDATE OR IGNORE {table} SET scope=? WHERE scope='web:local'",
                    (target,),
                )
                moved += cur.rowcount
            if args.dry_run:
                db.rollback()
    except (OSError, ValueError, sqlite3.Error) as error:
        print(f"Перенос отменён. {error}", file=sys.stderr)
        return 1
    print("Preview" if args.dry_run else "Moved", moved, "→", target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
