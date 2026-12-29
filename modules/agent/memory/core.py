"""Store individual claims with their sources and timestamps."""
from __future__ import annotations

import logging
import re
import sqlite3
import time

from ely.core import quiet

from .slots import canonical, is_multi, predicate

_log = logging.getLogger("ely.memory.core")

SCHEMA = """
CREATE TABLE IF NOT EXISTS entities (
    id      INTEGER PRIMARY KEY,
    scope   TEXT NOT NULL DEFAULT '',
    kind    TEXT NOT NULL,              -- person | model | project | object
    name    TEXT NOT NULL,
    aliases TEXT NOT NULL DEFAULT '',   -- pipe-separated aliases
    created REAL NOT NULL,
    UNIQUE(scope, kind, name)
);

CREATE TABLE IF NOT EXISTS claims (
    id        INTEGER PRIMARY KEY,
    entity    INTEGER NOT NULL,
    slot      TEXT NOT NULL,            -- attribute such as role, OS or preference
    value     TEXT NOT NULL,
    -- Require a source for every accepted claim.
    src_kind  TEXT NOT NULL DEFAULT '', -- message | episode | human
    src_id    INTEGER NOT NULL DEFAULT 0,
    -- A valid_to of zero means the claim is still current.
    valid_from REAL NOT NULL,
    valid_to   REAL NOT NULL DEFAULT 0,
    confidence REAL NOT NULL DEFAULT 0.5,
    status    TEXT NOT NULL DEFAULT 'pending',
                    -- pending    awaiting human review
                    -- active     confirmed and available to pages and search
                    -- superseded replaced by a new value
                    -- disputed   conflicts with another claim
                    -- rejected   declined by the reviewer
    created   REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS claims_entity ON claims(entity, slot);
CREATE INDEX IF NOT EXISTS claims_status ON claims(status);

-- Edges link entity records so a query can follow several relationships.
-- Each link requires evidence and human confirmation, just like a claim.
CREATE TABLE IF NOT EXISTS edges (
    id        INTEGER PRIMARY KEY,
    subject   INTEGER NOT NULL,         -- source entity
    predicate TEXT    NOT NULL,         -- relationship such as works on or uses
    object    INTEGER NOT NULL,         -- target entity
    src_kind  TEXT    NOT NULL DEFAULT '',
    src_id    INTEGER NOT NULL DEFAULT 0,
    quote     TEXT    NOT NULL DEFAULT '',
    valid_from REAL   NOT NULL,
    valid_to   REAL   NOT NULL DEFAULT 0,
    confidence REAL   NOT NULL DEFAULT 0.5,
    status    TEXT    NOT NULL DEFAULT 'pending',
    created   REAL    NOT NULL,
    UNIQUE(subject, predicate, object)
);
CREATE INDEX IF NOT EXISTS edges_subject ON edges(subject, status);
CREATE INDEX IF NOT EXISTS edges_object ON edges(object, status);
"""

GROUNDING = 0.66

SEMANTIC_GROUNDING = 0.45

TWIN_MATCH = 0.75

_grounding_fallbacks: list[str] = []

def grounding_fallbacks(clear: bool = True) -> list[str]:
    """Return semantic comparison failures since the previous call and clear them by default."""
    seen = list(_grounding_fallbacks)
    if clear:
        _grounding_fallbacks.clear()
    return seen

SAME_MOMENT = 3600.0

MIN_WORD = 4

def _words(text: str) -> list[str]:
    return [w[:6].lower() for w in re.split(r"\W+", str(text or ""))
            if len(w) >= MIN_WORD]

def grounding(value: str, source: str) -> float:

    words = set(_words(value))
    if not words:
        return 0.0
    low = str(source or "").lower()
    return sum(1 for w in words if w in low) / len(words)

def grounded(value: str, source: str, similarity=None) -> bool:

    if similarity is not None:
        try:
            near = float(similarity(value, source))
        except Exception as error:                       # noqa: BLE001

            near = -1.0
            _grounding_fallbacks.append(str(error))
        if near >= 0.0:

            return near >= SEMANTIC_GROUNDING or grounding(value, source) >= GROUNDING
    return grounding(value, source) >= GROUNDING

def normalize_name(name: str) -> str:

    from ely.core.language import unmix_scripts
    plain = unmix_scripts(str(name or ""))[0]
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s-]", " ", plain.lower())).strip()

def is_tautology(name: str, value: str, similarity=None) -> bool:

    left, right = normalize_name(name), normalize_name(value)
    if not left or not right:
        return False
    if left == right:
        return True
    extra = right.replace(left, " ").split()
    if left in right and all(w in GENERIC for w in extra):
        return True
    if similarity is not None and len(right) < 60:

        try:
            return float(similarity(value, name)) >= NAME_ECHO
        except Exception as fault:                                # noqa: BLE001
            quiet.warn(_log, "core.is_tautology: %s", fault)
            return False
    return False

NAME_ECHO = 0.65

GENERIC = {"проект", "программа", "модель", "система", "приложение", "бот",
           "агент", "сервис", "инструмент", "это", "называется", "имя",
           "название", "штука", "вещь"}

SHARED_KINDS = {"проект", "модель", "инструмент", "вещь", "место",
                "технология", "организация"}
SHARED_SCOPE = "общее"

def scope_for(kind: str, scope: str) -> str:

    return SHARED_SCOPE if str(kind or "").strip().lower() in SHARED_KINDS \
        else scope

class Core:
    """Store entities and claims, applying deterministic rules to model suggestions."""

    def __init__(self, db, log=None) -> None:
        self.db = db
        self.log = log
        self.db.executescript(SCHEMA)

        cols = {r[1] for r in self.db.execute("PRAGMA table_info(claims)")}
        if "quote" not in cols:
            self.db.execute("ALTER TABLE claims ADD COLUMN quote TEXT "
                            "NOT NULL DEFAULT ''")
        self.db.commit()

    def person(self, scope: str) -> tuple[int, str]:

        row = self.db.execute(
            "SELECT e.id, e.name, COUNT(c.id) n FROM entities e "
            "LEFT JOIN claims c ON c.entity=e.id "
            "AND c.status IN ('active','pending','disputed') "
            "WHERE e.scope=? AND e.kind='человек' "
            "GROUP BY e.id ORDER BY n DESC, e.id LIMIT 1", (scope,)).fetchone()
        return (int(row[0]), str(row[1])) if row else (0, "")

    def known_text(self, entity_id: int, limit: int = 2400,
                   each: int = 170) -> str:

        by_slot: dict[str, list[str]] = {}
        for row in self.db.execute(
                "SELECT slot, value FROM claims WHERE entity=? "
                "AND status='active' AND (valid_to=0 OR valid_to>?) "
                "ORDER BY slot, id", (entity_id, time.time())):

            value = row[1] if len(row[1]) <= each else row[1][:each].rsplit(" ", 1)[0] + "…"
            by_slot.setdefault(row[0], []).append(value)
        lines = [f"- {slot}: " + "; ".join(values)
                 for slot, values in by_slot.items()]
        text = "\n".join(lines)
        if len(text) > limit:
            text = text[:limit].rsplit("\n", 1)[0] + "\n- …"
        return text

    def entity(self, kind: str, name: str, scope: str = "",
               create: bool = True) -> int:

        want = normalize_name(name)
        if not want:
            return 0

        home = scope_for(kind, scope)

        look = [home] if home == scope else [home, scope]
        rows = list(self.db.execute(
            "SELECT id, name, aliases, kind FROM entities "
            f"WHERE scope IN ({','.join('?' * len(look))})", tuple(look)))
        for row in rows:
            names = [row[1]] + [a for a in (row[2] or "").split("|") if a]
            if any(normalize_name(n) == want for n in names):
                if row[3] != kind and self.log:
                    self.log.info("сущность «%s» уже есть как «%s», не плодим "
                                  "вторую как «%s»", row[1], row[3], kind)
                return int(row[0])
        if not create:
            return 0
        from ely.core.language import unmix_scripts
        clean = unmix_scripts(name.strip())[0]
        self.db.execute(
            "INSERT INTO entities(scope,kind,name,aliases,created)"
            " VALUES(?,?,?,'',?)", (home, kind, clean, time.time()))
        self.db.commit()
        row = self.db.execute(
            "SELECT id FROM entities WHERE scope=? AND kind=? AND name=?",
            (home, kind, clean)).fetchone()
        return int(row[0]) if row else 0

    def link(self, subject_id: int, predicate_name: str, object_id: int,
             quote: str, src_kind: str = "", src_id: int = 0,
             confidence: float = 0.5, similarity=None) -> tuple[str, str]:

        name, why = predicate(predicate_name)
        if not name:
            return "не та связь", why
        if subject_id == object_id:
            return "пусто", "связь сущности с самой собой ничего не говорит"
        rows = {int(r[0]): r[1] for r in self.db.execute(
            "SELECT id, name FROM entities WHERE id IN (?,?)",
            (subject_id, object_id))}
        if len(rows) < 2:
            return "отклонено", "одной из сущностей нет"

        source = str(quote or "")
        missing = [n for n in rows.values()
                   if not grounded(n, source, similarity)]
        if missing:
            return "не заземлено", (
                f"в цитате нет упоминания: {', '.join(missing)}. "
                f"Связь без обеих сторон в источнике — догадка о том, "
                f"что к чему относится.")

        same = self.db.execute(
            "SELECT id, status FROM edges WHERE subject=? AND predicate=? "
            "AND object=?", (subject_id, name, object_id)).fetchone()
        if same is not None:
            return "дубликат", f"такая связь уже есть ({same[1]})"

        now = time.time()
        self.db.execute(
            "INSERT INTO edges(subject,predicate,object,src_kind,src_id,"
            "quote,valid_from,confidence,status,created)"
            " VALUES(?,?,?,?,?,?,?,?,'pending',?)",
            (subject_id, name, object_id, src_kind, src_id, source[:400],
             now, confidence, now))
        self.db.commit()
        return "ждёт решения", f"{rows[subject_id]} {name} {rows[object_id]}"

    def links(self, entity_id: int, depth: int = 1,
              include_pending: bool = False) -> list[dict]:

        seen = {int(entity_id)}
        out: list[dict] = []
        frontier = [int(entity_id)]
        allowed = ("pending", "active") if include_pending else ("active",)
        marks = ",".join("?" * len(allowed))
        for step in range(max(1, min(2, depth))):
            if not frontier:
                break
            holes = ",".join("?" * len(frontier))
            rows = self.db.execute(
                f"SELECT e.id, e.subject, e.predicate, e.object, e.status, "
                f"a.name, b.name FROM edges e "
                f"JOIN entities a ON a.id=e.subject "
                f"JOIN entities b ON b.id=e.object "
                f"WHERE e.status IN ({marks}) AND e.valid_to=0 "
                f"AND (e.subject IN ({holes}) OR e.object IN ({holes}))",
                (*allowed, *frontier, *frontier)).fetchall()
            nxt = []
            for row in rows:
                if any(o["id"] == row[0] for o in out):
                    continue
                out.append({"id": row[0], "subject": row[1],
                            "predicate": row[2], "object": row[3],
                            "status": row[4], "from": row[5], "to": row[6],
                            "step": step + 1})
                for side in (row[1], row[3]):
                    if side not in seen:
                        seen.add(side)
                        nxt.append(side)
            frontier = nxt
        return out

    def confirm_link(self, edge_id: int, keep: bool) -> tuple[bool, str]:
        """Record the user's decision to accept or reject a link."""
        row = self.db.execute(
            "SELECT e.predicate, a.name, b.name FROM edges e "
            "JOIN entities a ON a.id=e.subject "
            "JOIN entities b ON b.id=e.object WHERE e.id=?",
            (edge_id,)).fetchone()
        if row is None:
            return False, "нет такой связи"
        self.db.execute("UPDATE edges SET status=? WHERE id=?",
                        ("active" if keep else "rejected", edge_id))
        self.db.commit()
        return True, (f"{row[1]} {row[0]} {row[2]} — "
                      f"{'принято' if keep else 'отклонено'}")

    def waiting_links(self, scope: str = "", limit: int = 50) -> list[dict]:
        """List links awaiting confirmation."""
        sql = ("SELECT e.id, a.name, e.predicate, b.name, e.quote "
               "FROM edges e JOIN entities a ON a.id=e.subject "
               "JOIN entities b ON b.id=e.object WHERE e.status='pending'")
        args: tuple = ()
        if scope:
            sql += " AND a.scope IN (?,?)"
            args = (scope, SHARED_SCOPE)
        return [{"id": r[0], "from": r[1], "predicate": r[2], "to": r[3],
                 "quote": r[4]}
                for r in self.db.execute(sql + " LIMIT ?", (*args, limit))]

    def merge(self, keep_id: int, drop_id: int) -> tuple[bool, str]:

        if keep_id == drop_id:
            return False, "это одна и та же карточка"
        rows = {int(r[0]): r for r in self.db.execute(
            "SELECT id, name, aliases, scope, kind FROM entities "
            "WHERE id IN (?,?)", (keep_id, drop_id))}
        keep, drop = rows.get(keep_id), rows.get(drop_id)
        if keep is None or drop is None:
            return False, "одной из карточек нет"
        if keep[3] != drop[3]:

            return False, "карточки из разных областей, слияние запрещено"

        names = [drop[1]] + [a for a in (drop[2] or "").split("|") if a]
        for alias in names:
            self.add_alias(keep_id, alias)

        moved = dropped = 0
        for claim in self.db.execute(
                "SELECT id, slot, value FROM claims WHERE entity=?",
                (drop_id,)).fetchall():
            same = self.db.execute(
                "SELECT id FROM claims WHERE entity=? AND slot=? AND value=?",
                (keep_id, claim[1], claim[2])).fetchone()
            if same is not None:

                self.db.execute("DELETE FROM claims WHERE id=?", (claim[0],))
                dropped += 1
                continue
            self.db.execute("UPDATE claims SET entity=? WHERE id=?",
                            (keep_id, claim[0]))
            moved += 1

        edges = 0
        for table_side in ("subject", "object"):
            for row in self.db.execute(
                    f"SELECT id FROM edges WHERE {table_side}=?",
                    (drop_id,)).fetchall():
                try:
                    self.db.execute(
                        f"UPDATE edges SET {table_side}=? WHERE id=?",
                        (keep_id, row[0]))
                    edges += 1
                except sqlite3.IntegrityError:

                    self.db.execute("DELETE FROM edges WHERE id=?", (row[0],))
        self.db.execute("DELETE FROM edges WHERE subject=object")
        self.db.execute("DELETE FROM entities WHERE id=?", (drop_id,))
        self.db.commit()
        if self.log:
            self.log.info("слито «%s» → «%s»: перенесено %d, связей %d, "
                          "дубликатов %d", drop[1], keep[1], moved, edges,
                          dropped)
        return True, (f"«{drop[1]}» слито в «{keep[1]}»: перенесено {moved} "
                      f"утверждений и {edges} связей, дубликатов схлопнуто "
                      f"{dropped}")

    def merge_candidates(self, scope: str = "",
                         similarity=None) -> list[dict]:

        rows = [dict(zip(("id", "name", "kind"), r, strict=True))
                for r in self.db.execute(
                    "SELECT id, name, kind FROM entities WHERE scope=?"
                    if scope else "SELECT id, name, kind FROM entities",
                    (scope,) if scope else ())]
        out = []
        for i, left in enumerate(rows):
            for right in rows[i + 1:]:
                why = self._twin_reason(left["name"], right["name"],
                                        similarity)
                if why:
                    out.append({"keep": left, "drop": right, "why": why})
        return out

    @staticmethod
    def _looks_same(name: str) -> str:

        table = str.maketrans("aAcCeEoOpPxXyYTHKMB",
                              "аАсСеЕоОрРхХуУТНКМВ")
        return normalize_name(name).translate(table)

    def _twin_reason(self, left: str, right: str, similarity=None) -> str:
        a, b = normalize_name(left), normalize_name(right)
        if not a or not b or a == b:
            return ""
        if self._looks_same(left) == self._looks_same(right):
            return "имена различаются только неразличимыми на вид буквами"
        if a in b or b in a:
            return "одно имя целиком содержится в другом"
        if similarity is not None:
            try:
                near = float(similarity(left, right))
            except Exception as fault:                            # noqa: BLE001
                quiet.warn(_log, "core._twin_reason: %s", fault)
                return ""
            if near >= TWIN_MATCH:
                return f"близки по смыслу ({near:.2f})"
        return ""

    def add_alias(self, entity_id: int, alias: str) -> bool:
        """Add an alias without merging the entities."""
        row = self.db.execute("SELECT aliases FROM entities WHERE id=?",
                              (entity_id,)).fetchone()
        if row is None:
            return False
        have = [a for a in (row[0] or "").split("|") if a]
        if any(normalize_name(a) == normalize_name(alias) for a in have):
            return False
        self.db.execute("UPDATE entities SET aliases=? WHERE id=?",
                        ("|".join(have + [alias.strip()]), entity_id))
        self.db.commit()
        return True

    def offer(self, entity_id: int, slot: str, value: str, source: str,
              src_kind: str = "message", src_id: int = 0,
              said_at: float = 0.0, confidence: float = 0.5,
              similarity=None) -> tuple[str, str]:

        value = str(value or "").strip()
        slot = str(slot or "").strip().lower()
        raw_slot = slot
        if not (entity_id and slot and value):
            return "отклонено", "пустое утверждение"

        row = self.db.execute("SELECT name, kind FROM entities WHERE id=?",
                              (entity_id,)).fetchone()
        if row is None:
            return "отклонено", "сущности нет"
        name, kind = row[0], row[1]

        slot, why = canonical(slot, kind, similarity)
        if not slot:

            return "не тот признак", why or f"«{raw_slot}» не в словаре"

        if is_tautology(name, value, similarity):
            return "пусто", f"«{value}» повторяет имя сущности"

        if not grounded(value, source, similarity):
            return ("не заземлено",
                    f"в источнике нашлось {grounding(value, source):.0%} слов "
                    f"утверждения и смысл не совпал")

        said_at = said_at or time.time()
        rows = self.db.execute(
            "SELECT id, value, valid_from, status FROM claims "
            "WHERE entity=? AND slot=? "
            "AND status IN ('active','disputed','pending')",
            (entity_id, slot)).fetchall()

        for row in rows:
            if normalize_name(row[1]) == normalize_name(value):
                return "дубликат", f"уже записано как #{row[0]}"

        if rows:

            if is_multi(slot, kind):
                new_id = self._insert(entity_id, slot, value, src_kind, src_id,
                                      said_at, confidence, "pending", quote=source)
                return "ждёт решения", f"#{new_id}, добавлено к списку"

            older = [r for r in rows if said_at - r[2] > SAME_MOMENT]
            newer = [r for r in rows if r[2] - said_at > SAME_MOMENT]
            same = [r for r in rows if abs(r[2] - said_at) <= SAME_MOMENT]
            if older and not newer and not same:

                new_id = self._insert(entity_id, slot, value, src_kind, src_id,
                                      said_at, confidence, "pending", quote=source)
                return ("сменилось",
                        f"прежнее ({older[0][1]}) закроется после "
                        f"подтверждения нового #{new_id}")

            for row in rows:
                self.db.execute("UPDATE claims SET status='disputed' WHERE id=?",
                                (row[0],))
            new_id = self._insert(entity_id, slot, value, src_kind, src_id,
                                  said_at, confidence, "disputed", quote=source)
            return ("спор", f"расходится с «{rows[0][1]}», оба помечены")

        new_id = self._insert(entity_id, slot, value, src_kind, src_id,
                              said_at, confidence, "pending", quote=source)
        return "ждёт решения", f"#{new_id}"

    def _insert(self, entity_id: int, slot: str, value: str, src_kind: str,
                src_id: int, said_at: float, confidence: float,
                status: str, quote: str = "") -> int:
        inserted = self.db.execute(
            "INSERT INTO claims(entity,slot,value,src_kind,src_id,valid_from,"
            "confidence,status,created,quote) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (entity_id, slot, value, src_kind, src_id, said_at,
             confidence, status, time.time(), str(quote or "")[:600]))
        self.db.commit()
        return int(inserted.lastrowid)

    def audit(self, scope: str = "") -> dict:

        where = " WHERE scope=?" if scope else ""
        args = (scope,) if scope else ()
        out: dict = {"пустых": [], "тавтологий": [], "одноимённых": [],
                     "споров": 0, "сущностей": 0, "утверждений": 0}

        names: dict[str, list] = {}
        for row in self.db.execute(
                f"SELECT id, name, kind FROM entities{where}", args):
            out["сущностей"] += 1
            names.setdefault(normalize_name(row[1]), []).append(
                f"{row[1]} ({row[2]})")
            live = self.db.execute(
                "SELECT count(*) FROM claims WHERE entity=? "
                "AND status IN ('active','disputed','pending')",
                (row[0],)).fetchone()
            if not live or live[0] == 0:
                out["пустых"].append(f"{row[1]} ({row[2]})")
            for claim in self.db.execute(
                    "SELECT id, value FROM claims WHERE entity=? "
                    "AND status IN ('active','pending')", (row[0],)):
                out["утверждений"] += 1
                if is_tautology(row[1], claim[1]):
                    out["тавтологий"].append(f"#{claim[0]} {row[1]}: {claim[1]}")

        out["одноимённых"] = [v for v in names.values() if len(v) > 1]
        out["споров"] = len(self.disputes(scope))
        return out

    def audit_text(self, scope: str = "") -> str:
        """Describe the findings and explicitly report a clean result when the list is empty."""
        a = self.audit(scope)
        head = (f"Ядро: {a['сущностей']} сущностей, "
                f"{a['утверждений']} утверждений")
        beefs = []
        if a["пустых"]:
            beefs.append(f"Пустые карточки ({len(a['пустых'])}): "
                         + ", ".join(a["пустых"][:8]))
        if a["тавтологий"]:
            beefs.append(f"Ничего не говорят ({len(a['тавтологий'])}):\n  "
                         + "\n  ".join(a["тавтологий"][:8]))
        if a["одноимённых"]:
            beefs.append("Одно имя, разные карточки: "
                         + "; ".join(" = ".join(g) for g in a["одноимённых"][:5]))
        if a["споров"]:
            beefs.append(f"Ждут решения: {a['споров']}")
        return head + ("\n\n" + "\n".join(beefs) if beefs else "\nПретензий нет.")

    def claims(self, entity_id: int, at: float = 0.0,
               include_disputed: bool = True,
               include_pending: bool = False) -> list[dict]:

        at = at or time.time()

        states = ["active", "superseded"]
        if include_disputed:
            states.append("disputed")
        if include_pending:
            states.append("pending")
        rows = self.db.execute(
            f"SELECT id, slot, value, valid_from, valid_to, status, confidence,"
            f" src_kind, src_id FROM claims WHERE entity=? "
            f"AND status IN ({','.join('?' * len(states))}) "
            f"ORDER BY slot, valid_from DESC", (entity_id, *states)).fetchall()
        out = []
        for row in rows:
            if row[3] > at or (row[4] and row[4] < at):
                continue
            out.append({"id": row[0], "slot": row[1], "value": row[2],
                        "since": row[3], "until": row[4], "status": row[5],
                        "confidence": row[6],
                        "source": f"{row[7]}#{row[8]}" if row[7] else ""})
        return out

    def history(self, entity_id: int, slot: str) -> list[dict]:
        """Return the full history of an attribute, including superseded values."""
        return [{"value": r[0], "since": r[1], "until": r[2], "status": r[3]}
                for r in self.db.execute(
                    "SELECT value, valid_from, valid_to, status FROM claims "
                    "WHERE entity=? AND slot=? ORDER BY valid_from DESC",
                    (entity_id, slot))]

    def changed_slots(self, entity_id: int) -> list[tuple[str, list[dict]]]:

        out = []
        slots = {r[0] for r in self.db.execute(
            "SELECT DISTINCT slot FROM claims WHERE entity=?",
            (entity_id,))}
        for slot in sorted(slots):
            rows = self.history(entity_id, slot)
            if len(rows) > 1:
                out.append((slot, rows))
        return out

    def pending_private(self, scope: str, claim_id: int | None = None) -> dict | None:
        if not scope or scope == SHARED_SCOPE:
            return None
        row = self.db.execute(
            "SELECT c.id, e.name, c.slot, c.value, c.quote FROM claims c "
            "JOIN entities e ON e.id=c.entity WHERE c.status='pending' AND e.scope=? "
            "AND (? IS NULL OR c.id=?) ORDER BY c.id LIMIT 1",
            (scope, claim_id, claim_id),
        ).fetchone()
        if row:
            return {"id": row[0], "entity": row[1], "slot": row[2], "value": row[3], "quote": row[4] or ""}
        return None

    def waiting(self, scope: str = "", limit: int = 50) -> list[dict]:

        sql = ("SELECT c.id, e.name, e.kind, c.slot, c.value, c.src_kind, "
               "c.src_id, e.id, c.quote FROM claims c "
               "JOIN entities e ON e.id=c.entity WHERE c.status='pending'")
        args: tuple = ()
        if scope:

            sql += " AND e.scope IN (?,?)"
            args = (scope, SHARED_SCOPE)
        return [{"id": r[0], "entity": r[1], "kind": r[2], "slot": r[3],
                 "value": r[4], "source": f"{r[5]}#{r[6]}" if r[5] else "",
                 "entity_id": r[7], "quote": r[8] or ""}
                for r in self.db.execute(
                    sql + " ORDER BY e.name, c.slot, c.id LIMIT ?",
                    (*args, limit))]

    def waiting_in(self, scopes: list[str], limit: int = 200) -> list[dict]:

        seen: dict[int, dict] = {}
        for scope in scopes:
            for item in self.waiting(scope=scope, limit=limit):
                seen.setdefault(item["id"], item)
        return list(seen.values())

    def confirm(self, claim_id: int, keep: bool) -> str:

        row = self.db.execute(
            "SELECT c.value, c.status, c.entity, c.slot, c.valid_from, e.kind "
            "FROM claims c LEFT JOIN entities e ON e.id=c.entity WHERE c.id=?",
            (claim_id,)).fetchone()
        if row is None:
            return f"утверждения #{claim_id} нет"
        if row[1] != "pending":

            return f"«{row[0][:60]}» уже решено ({row[1]})"
        self.db.execute("UPDATE claims SET status=? WHERE id=?",
                        ("active" if keep else "rejected", claim_id))
        if keep and not is_multi(row[3], row[5] or ""):

            self.db.execute(
                "UPDATE claims SET status='superseded', valid_to=? "
                "WHERE entity=? AND slot=? AND id<>? AND status='active' "
                "AND valid_from<?", (row[4], row[2], row[3], claim_id, row[4]))
        self.db.commit()
        return f"«{row[0][:60]}» {'принято' if keep else 'отклонено'}"

    def disputes(self, scope: str = "") -> list[dict]:

        sql = ("SELECT c.id, e.name, c.slot, c.value, c.valid_from, e.id "
               "FROM claims c JOIN entities e ON e.id=c.entity "
               "WHERE c.status='disputed'")
        args: tuple = ()
        if scope:

            sql += " AND e.scope IN (?,?)"
            args = (scope, SHARED_SCOPE)
        return [{"id": r[0], "entity": r[1], "entity_id": r[5], "slot": r[2],
                 "value": r[3], "since": r[4]}
                for r in self.db.execute(sql + " ORDER BY c.slot", args)]

    def refused(self, limit: int = 40, *, scope: str = "") -> list[tuple[str, str, str]]:

        rows = self.db.execute(
            "SELECT e.name, c.slot, c.value FROM claims c JOIN entities e "
            "ON e.id = c.entity WHERE c.status='rejected' AND e.scope=? "
            "ORDER BY c.id DESC LIMIT ?", (scope, int(limit))).fetchall()
        return [(str(r[0]), str(r[1]), str(r[2])) for r in rows]

    def resolve(self, claim_id: int, keep: bool) -> str:

        row = self.db.execute(
            "SELECT entity, slot, value FROM claims WHERE id=?",
            (claim_id,)).fetchone()
        if row is None:
            return f"утверждения #{claim_id} нет"
        if keep:
            self.db.execute("UPDATE claims SET status='active' WHERE id=?",
                            (claim_id,))
            self.db.execute(
                "UPDATE claims SET status='rejected' WHERE entity=? AND slot=?"
                " AND id<>? AND status='disputed'", (row[0], row[1], claim_id))
        else:
            self.db.execute("UPDATE claims SET status='rejected' WHERE id=?",
                            (claim_id,))
            left = self.db.execute(
                "SELECT count(*) FROM claims WHERE entity=? AND slot=? "
                "AND status='disputed'", (row[0], row[1])).fetchone()
            if left and left[0] == 1:

                self.db.execute(
                    "UPDATE claims SET status='active' WHERE entity=? AND "
                    "slot=? AND status='disputed'", (row[0], row[1]))
        self.db.commit()
        return f"«{row[2]}» {'принято' if keep else 'отклонено'}"
