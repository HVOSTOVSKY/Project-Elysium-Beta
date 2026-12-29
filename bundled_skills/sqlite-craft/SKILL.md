---
name: sqlite-craft
description: Use this guide to work with SQLite. Inspect the schema, migrations, indexes, constraints and expected transaction boundaries.
stage: tested
tags: database query,sqlite database
tools: sandbox_run, search_files
author: Elysium
created: 2026-09-24
updated: 2026-12-28
---

# Work with SQLite

## Before you start

Inspect the schema, migrations, indexes, constraints and expected transaction boundaries. Use an isolated backup for changes. Determine which connections may read or write concurrently and how foreign keys are enabled.

## Procedure

Bind values rather than interpolating SQL. Keep write transactions short and roll back the whole change on failure. Add indexes for measured queries and inspect EXPLAIN QUERY PLAN. Migrate old rows explicitly, including null and duplicate values.

## Test the durable state

Use the store transaction context for related writes. Bind parameters and access named columns explicitly. Keep network work outside write transactions. Check the query plan before adding an index. For FTS5 keep index updates and source changes consistent and verify edits and deletes. Test both a new database and an existing schema. Hold a second connection open to exercise contention, then roll back, restart and check that a repeated request has no duplicate effect.

## Check a migration on a copy

Locate migrations with `search_files(pattern="CREATE TABLE", path=source_root, glob="*.py")`. For a disposable baseline, `sandbox_run(code="import sqlite3\ndb = sqlite3.connect(':memory:')\nprint(db.execute('PRAGMA integrity_check').fetchone()[0])\ndb.close()")` should print ok. This checks only the temporary database.

For the migration fixture inspect PRAGMA table_info before and after. Enable foreign keys for each connection and run PRAGMA foreign_key_check separately. Bound the wait for a busy writer with busy_timeout. Use EXPLAIN QUERY PLAN on the actual filtered query and check that a deleted row disappears from FTS5 results after commit.

## Check full-text search after a change

The store uses `sqlite3.Row` for named columns. For an external-content FTS5 index, inspect the INSERT, UPDATE and DELETE triggers. On a disposable database, insert a distinctive term, replace it and then delete the row. Check both terms at each step after commit. Query the index with MATCH because an ordinary table scan can read through to the content table even when the index is stale.

Use `fts_query` from `src/ely/core/store.py` for user text. It builds search prefixes and handles Russian spelling variants. Treat an empty query separately. The following in-memory example checks parameter binding and removal of old terms. Repeat the same sequence through the application's own migrations and triggers.

```python
import sqlite3
from contextlib import closing
from ely.core.store import fts_query

with closing(sqlite3.connect(":memory:")) as db:
    db.row_factory = sqlite3.Row
    db.execute("CREATE VIRTUAL TABLE notes USING fts5(body)")
    def matches(word):
        return [r["body"] for r in db.execute(
            "SELECT body FROM notes WHERE notes MATCH ?", (fts_query(word),)
        )]
    with db:
        db.execute("INSERT INTO notes(rowid, body) VALUES(1, 'harbour')")
    assert matches("harbour") == ["harbour"]
    with db:
        db.execute("UPDATE notes SET body='garden' WHERE rowid=1")
    assert not matches("harbour") and matches("garden") == ["garden"]
    with db:
        db.execute("DELETE FROM notes WHERE rowid=1")
    assert not matches("garden")
```

## Verification

Verify a clean database, upgrade from an older fixture, repeated migration and interrupted writes. Check row counts, constraints and integrity after reopening. Preserve user data and avoid copying a live database without accounting for its journal.
