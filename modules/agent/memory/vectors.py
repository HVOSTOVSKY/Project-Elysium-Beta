"""Search memory by semantic similarity using vectors."""
from __future__ import annotations

import json
import logging
import math
import struct
import urllib.error
import urllib.request

from ely.core import quiet

_log = logging.getLogger("ely.memory.vectors")

QUERY_INSTRUCT = ("Instruct: Given a question, retrieve passages from a "
                  "personal assistant's memory that answer it\nQuery: ")

def query_prefix(model: str) -> str:

    return QUERY_INSTRUCT if "qwen3" in str(model or "").lower() else ""

def sense_defaults(model: str) -> tuple[float, float]:

    return (0.33, 0.17) if "qwen3" in str(model or "").lower() else (0.46, 0.12)

def pack(vector: list[float]) -> bytes:
    """Normalize a vector to unit length and encode it as bytes."""
    norm = math.sqrt(sum(x * x for x in vector)) or 1.0
    return struct.pack(f"<{len(vector)}f", *(x / norm for x in vector))

def unpack(blob: bytes) -> tuple[float, ...]:
    return struct.unpack(f"<{len(blob) // 4}f", blob)

def similarity(a, b) -> float:

    return sum(x * y for x, y in zip(a, b, strict=True))

class Embedder:

    def __init__(self, url: str, model: str = "ely-embed",
                 timeout: float = 60.0, log=None, server=None) -> None:
        self.url = url.rstrip("/")
        self.model = model
        self.timeout = timeout
        self.log = log

        self.server = server
        self.dim = 0
        self.last_error = ""

    def alive(self) -> bool:
        if self.server is not None:
            return self.server.alive()
        try:
            with urllib.request.urlopen(f"{self.url}/health",
                                        timeout=3) as response:
                return response.status == 200
        except (urllib.error.URLError, OSError):
            return False

    def ready(self) -> bool:
        """Start the server if necessary and check that it responds."""
        if self.server is None:
            return self.alive()
        if not self.server.ensure():
            self.last_error = self.server.last_error
            return False
        return True

    def embed(self, texts: list[str], query: bool = False,
              timeout: float | None = None) -> list[bytes]:

        clean = [t.strip()[:4000] for t in texts if t and t.strip()]
        if not clean:
            return []
        if not self.ready():
            return []
        if query:
            clean = [query_prefix(self.model) + t for t in clean]
        body = json.dumps({"input": clean, "model": self.model}).encode()
        request = urllib.request.Request(
            f"{self.url}/v1/embeddings", body,
            {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=timeout or self.timeout) \
                    as answer:
                data = json.load(answer)
        except (urllib.error.URLError, OSError, ValueError) as error:
            self.last_error = str(error)
            if self.log is not None:
                self.log.warning("эмбеддинги недоступны: %s", error)
            return []
        out = []
        for row in data.get("data", []):
            vector = row.get("embedding") or []
            if vector:
                self.dim = len(vector)
                out.append(pack(vector))
        return out

SCHEMA = """
CREATE TABLE IF NOT EXISTS vectors (
    kind   TEXT NOT NULL,          -- fact | episode | scene | kb | page
    ref    INTEGER NOT NULL,       -- record ID in the source table
    part   INTEGER NOT NULL DEFAULT 0,  -- chunk index, or zero for a complete text
    scope  TEXT NOT NULL DEFAULT '',    -- empty for shared records
    model  TEXT NOT NULL DEFAULT '',    -- embedding model alias used to isolate incompatible vectors
    text   TEXT NOT NULL,
    vec    BLOB NOT NULL,
    built  REAL NOT NULL,
    PRIMARY KEY (kind, ref, part)
);
CREATE INDEX IF NOT EXISTS vectors_scope ON vectors(scope);
CREATE INDEX IF NOT EXISTS vectors_model ON vectors(model);
"""

class VectorIndex:

    def __init__(self, db, log=None) -> None:
        self.db = db
        self.log = log
        self._migrate()
        self.db.executescript(SCHEMA)
        self.db.commit()

    def _migrate(self) -> None:

        try:
            cols = {row[1] for row in
                    self.db.execute("PRAGMA table_info(vectors)")}
        except Exception as error:                       # noqa: BLE001
            quiet.warn(_log, "vectors._migrate: %s", error)

            if self.log:
                self.log.error("схему указателя не прочитать (%s) — "
                               "проверка формы НЕ выполнена, указатель "
                               "может остаться старым", error)
            return
        if cols and ("part" not in cols or "model" not in cols):
            if self.log:
                self.log.warning("указатель пересоздаётся: форма устарела "
                                 "(%s)", ", ".join(sorted(cols)) or "пусто")
            self.db.execute("DROP TABLE vectors")
            self.db.commit()

    def put(self, rows, model: str = "") -> int:
        """Store a batch of (kind, ID, chunk, scope, text, vector) tuples."""
        if not rows:
            return 0
        import time as _time
        now = _time.time()
        for kind, ref, part, scope, text, vec in rows:
            self.db.execute(
                "INSERT OR REPLACE INTO vectors"
                "(kind,ref,part,scope,model,text,vec,built)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (kind, ref, part, scope, model, text, vec, now))
        self.db.commit()
        return len(rows)

    def known_parts(self, model: str = "") -> set[tuple[str, int, int]]:

        return {(row[0], row[1], row[2]) for row in
                self.db.execute("SELECT kind, ref, part FROM vectors "
                                "WHERE model=?", (model,))}

    def known_texts(self, model: str = "") -> dict[tuple[str, int, int], str]:

        return {(row[0], row[1], row[2]): row[3] for row in
                self.db.execute("SELECT kind, ref, part, text FROM vectors "
                                "WHERE model=?", (model,))}

    def prune(self, keep: set[tuple[str, int, int]], scopes: list[str]) -> int:

        allowed = set(scopes) | {""}
        gone = [(k, r, p) for k, r, p, sc in self.db.execute(
                    "SELECT kind, ref, part, scope FROM vectors")
                if sc in allowed and (k, r, p) not in keep]
        for key in gone:
            self.db.execute("DELETE FROM vectors WHERE kind=? AND ref=? AND part=?", key)
        if gone:
            self.db.commit()
        return len(gone)

    def count(self) -> dict[str, int]:
        return {row[0]: row[1] for row in self.db.execute(
            "SELECT kind, count(*) FROM vectors GROUP BY kind")}

    def search(self, vector: bytes, scope: str, limit: int = 10,
               kinds: tuple[str, ...] = (), model: str = "",
               background: list[float] | None = None,
               ) -> list[tuple[float, str, int, int, str]]:

        query = unpack(vector)
        sql = ("SELECT kind, ref, part, text, vec FROM vectors "
               "WHERE (scope=? OR scope='') AND model=?")
        args: list = [scope, model]
        if kinds:
            sql += f" AND kind IN ({','.join('?' * len(kinds))})"
            args += list(kinds)
        scored = []
        for row in self.db.execute(sql, tuple(args)):
            scored.append((similarity(query, unpack(row[4])),
                           row[0], row[1], row[2], row[3]))
        scored.sort(key=lambda item: -item[0])

        if kinds == ("procedure",):
            # Compare distinct guides, not multiple chunks of the same guide.
            best: dict[int, tuple[float, str, int, int, str]] = {}
            for hit in scored:
                best.setdefault(hit[2], hit)
            scored = list(best.values())
            if len(scored) == 1:
                return scored[:limit]
        if background is not None and scored:
            background.append(scored[len(scored) // 2][0])
        return scored[:limit]

RRF_K = 60

def fuse(*ranked: list) -> list:

    score: dict = {}
    for items in ranked:
        for place, key in enumerate(items, start=1):
            score[key] = score.get(key, 0.0) + 1.0 / (RRF_K + place)
    return sorted(score, key=lambda key: -score[key])
