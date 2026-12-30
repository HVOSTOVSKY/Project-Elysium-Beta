"""Six per-party restore points with monotonic revisions across branches."""

import json
import re
from contextlib import contextmanager
from contextvars import ContextVar

from ely.core.scope import current_scope

from . import campaigns, journal
from .saving import saving

KEEP_SAVES = 6
_PENDING_MOVE = ContextVar("gm_pending_move", default=None)
KEEP_RECEIPTS = 64


def read_point(raw, current):
    """Read one predecessor without crossing a campaign lifetime or a broken link."""
    try:
        state = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    if not isinstance(state, dict) or state.get("mode") != "open":
        return None
    if any(state.get(k) != current.get(k) for k in ("seed", "created_at")):
        return None
    turn = state.get("turn")
    if type(turn) is not int or not 0 <= turn < current["turn"]:
        return None
    if type(state.get("hour")) is not int or type(state.get("minute", 0)) is not int:
        return None
    if not all(isinstance(state.get(k), dict) for k in ("ledger", "bag")):
        return None
    if not isinstance(state.get("title", ""), str):
        return None
    if not all(isinstance(state.get(k), str) for k in ("world", "name", "location")):
        return None
    for key in ("heroes", "npcs"):
        group = state.get(key, {})
        if not isinstance(group, dict) or not all(
            isinstance(v, dict) for v in group.values()
        ):
            return None
    history = state.get("history")
    if not isinstance(history, list):
        return None
    previous = 0
    for entry in history:
        if not isinstance(entry, dict):
            return None
        # Undo can leave gaps, but journal cursors require strictly increasing IDs.
        number = entry.get("turn")
        if type(number) is not int or not previous < number <= turn:
            return None
        previous = number
        if not all(isinstance(entry.get(k), str) for k in ("action", "text")):
            return None
        if not isinstance(entry.get("actor", ""), str):
            return None
        if any(type(entry.get(k, 0)) is not int for k in ("hour", "minute")):
            return None
    return state


def _restore_context(state, boundary, target):
    """Rebind only live decisions. Past events and journal turns keep their IDs."""
    if state.get("vacancies") == boundary:
        state["vacancies"] = target
    for key in ("study_card", "study_exit"):
        marker = state.get(key)
        if isinstance(marker, list) and marker and marker[0] == boundary:
            marker[0] = target
    for actor in (state, *state.get("heroes", {}).values()):
        for key in ("habit_context", "_work_event"):
            context = actor.get(key)
            if isinstance(context, dict) and context.get("turn") == boundary:
                context["turn"] = target


class Rewind:
    def setup_rewind(self):
        self.db.execute("""CREATE TABLE IF NOT EXISTS gm_snapshots(
              scope TEXT, campaign TEXT, revision INTEGER NOT NULL, world TEXT NOT NULL,
              PRIMARY KEY(scope,campaign,revision))""")
        if self.db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='gm_previous'"
        ).fetchone():
            self.db.execute("""INSERT OR IGNORE INTO gm_snapshots
                SELECT scope,campaign,revision,world FROM gm_previous""")
            self.db.execute("DELETE FROM gm_previous")

    def setup_receipts(self):
        self.db.execute("""CREATE TABLE IF NOT EXISTS gm_move_receipts(
            scope TEXT NOT NULL, campaign TEXT NOT NULL, revision INTEGER NOT NULL,
            move_id TEXT NOT NULL, PRIMARY KEY(scope,campaign,revision),
            UNIQUE(scope,campaign,move_id))""")
        self.db.execute("""CREATE TRIGGER IF NOT EXISTS gm_clear_move_receipts
            AFTER DELETE ON gm_campaign BEGIN
            DELETE FROM gm_move_receipts WHERE scope=OLD.scope AND campaign=OLD.campaign;
            END""")

    def _move_receipt(self, key, move_id):
        if not isinstance(move_id, str) or not re.fullmatch(r"[0-9a-f]{32}", move_id):
            raise ValueError("invalid move id")
        if not isinstance(key, str) or not 0 < len(key) <= 64:
            raise ValueError("invalid party")
        return self.db.execute(
            """SELECT r.revision, c.world, j.turn IS NOT NULL
               FROM gm_move_receipts r JOIN gm_campaign c USING(scope,campaign)
               LEFT JOIN gm_journal j ON j.scope=r.scope AND j.campaign=r.campaign
                                      AND j.turn=r.revision
               WHERE r.scope=? AND r.campaign=? AND r.move_id=?""",
            (current_scope(), key, move_id),
        ).fetchone()

    def move_revision(self, key, move_id):
        """Confirm only moves that still belong to the current timeline."""
        row = self._move_receipt(key, move_id)
        if not row:
            return None
        revision, raw, archived = row
        if archived:
            return revision
        state = json.loads(raw)
        if state.get("mode") != "open" or any(
            entry.get("turn") == revision for entry in state["history"]
        ):
            return revision
        return None

    @contextmanager
    def submitting(self, key, move_id, created, revision):
        if type(revision) is not int or type(created) not in (float, int):
            raise ValueError("invalid move")
        # An undone submission is still a duplicate, even after a client refresh.
        if self._move_receipt(key, move_id) is not None:
            raise ValueError("stale")
        state = self._read(key)
        if not state or state.get("created_at") != created or state["turn"] != revision:
            raise ValueError("stale")
        token = _PENDING_MOVE.set((self, current_scope(), key, revision, created, move_id))
        try:
            yield
        finally:
            _PENDING_MOVE.reset(token)

    def _record_move(self, scope, key, before, revision):
        pending = _PENDING_MOVE.get()
        if not pending or pending[:4] != (self, scope, key, revision - 1):
            return
        # Recheck the campaign inside the same transaction as the world update.
        if pending[4] != before.get("created_at"):
            raise ValueError("stale")
        if not self.db.execute(
            "INSERT OR IGNORE INTO gm_move_receipts VALUES(?,?,?,?)",
            (scope, key, revision, pending[5]),
        ).rowcount:
            raise ValueError("stale")
        self.db.execute(
            "DELETE FROM gm_move_receipts WHERE scope=? AND campaign=? AND revision<=?",
            (scope, key, revision - KEEP_RECEIPTS),
        )

    def can_undo(self, key, revision):
        return type(revision) is int and bool(self.snapshots(key, revision))

    def journal_archived(self, key):
        return self.db.execute(
            "SELECT 1 FROM gm_journal WHERE scope=? AND campaign=? LIMIT 1",
            (current_scope(), key),
        ).fetchone() is not None

    def journal_page(self, key, before, revision):
        return journal.page(self, key, before, revision)

    def remember_turn(self, key, before, revision):
        self._record_move(current_scope(), key, before, revision)
        journal.save_overflow(self.db, key, before)
        scope = current_scope()
        self.db.execute(
            "INSERT INTO gm_snapshots VALUES(?,?,?,?)",
            (scope, key, revision, campaigns.text(before)),
        )
        self.db.execute(
            """DELETE FROM gm_snapshots WHERE scope=? AND campaign=? AND revision IN
            (SELECT revision FROM gm_snapshots WHERE scope=? AND campaign=?
            ORDER BY revision DESC LIMIT -1 OFFSET ?)""",
            (scope, key, scope, key, KEEP_SAVES),
        )

    def _chain(self, key, current):
        revision = current["turn"]
        for row in self.db.execute(
            """SELECT revision,CAST(world AS BLOB) FROM gm_snapshots
                WHERE scope=? AND campaign=? ORDER BY revision DESC LIMIT ?""",
            (current_scope(), key, KEEP_SAVES),
        ):
            if row[0] != revision:
                break
            prior = read_point(row[1], current)
            if prior is None:
                break
            last = current["history"][-1] if current["history"] else {}
            yield revision, prior, last
            revision, current = prior["turn"], prior

    def snapshots(self, key, revision):
        current = self._read(key)
        if not current or current["turn"] != revision:
            return []
        return [
            {
                "revision": rev,
                "action": last.get("action", "")[:120],
                "actor": last.get("actor", ""),
                "place": prior["location"],
            }
            for rev, prior, last in self._chain(key, current)
        ]

    def rewind(self, key, revision, replacement=None, *, steps=1):
        if (
            type(steps) is not int
            or not 1 <= steps <= KEEP_SAVES
            or type(revision) is not int
        ):
            raise ValueError("invalid restore point")
        scope = current_scope()
        with saving(self.db, "gm.rewind"):
            source, current = self._read_snapshot(key)
            if not current or current["turn"] != revision:
                raise ValueError("stale")
            chain = list(self._chain(key, current))
            if len(chain) < steps:
                raise ValueError("no matching snapshot")
            selected, state, last = chain[steps - 1]
            boundary = state["turn"]
            before = state if replacement is not None else None
            target = revision if replacement is not None else revision + 1
            _restore_context(state, boundary, target)
            pending = state.pop("pending_scene", None)
            state["turn"] = revision
            state["ledger"]["ходов"] = revision
            if replacement is not None:
                state.pop("narration", None)
                state.pop("choices", None)
                state = campaigns.advance(
                    state, replacement, self.lines, hero=last.get("actor", "")
                )
            else:
                state["turn"] += 1
                state["ledger"]["ходов"] = state["turn"]
                # A restored move keeps its original journal number. Only a retry
                # for the new revision may supply the missing narration.
                if (
                    isinstance(pending, dict)
                    and pending.get("turn") == boundary
                    and state["history"]
                    and not state.get("narration")
                ):
                    state["pending_scene"] = {**pending, "turn": state["turn"]}
            raw = campaigns.text(state)
            if len(raw) > 500000:
                raise ValueError("too large")
            changed = self.db.execute(
                "UPDATE gm_campaign SET world=?, revision=? "
                "WHERE scope=? AND campaign=? AND revision=? AND world=?",
                (raw, state["turn"], scope, key, revision, source),
            )
            if not changed.rowcount:
                raise ValueError("stale")
            self.db.execute(
                "DELETE FROM gm_dialogue WHERE scope=? AND campaign=? AND turn>?",
                (scope, key, boundary),
            )
            self.db.execute(
                "DELETE FROM gm_activity WHERE scope=? AND campaign=? AND revision>?",
                (scope, key, boundary),
            )
            self.db.execute(
                "DELETE FROM gm_snapshots WHERE scope=? AND campaign=? AND revision>?",
                (scope, key, selected if replacement is not None else boundary),
            )
            journal.restore(self.db, key, state)
            self.reviews.clear(key)
            self.capture_turn(key, before, state, boundary=boundary)
            if replacement is not None:
                self.track_turn(key, state["turn"])
            self.db.execute(
                "UPDATE gm_snapshots SET revision=? WHERE scope=? AND campaign=? AND revision=?",
                (
                    state["turn"],
                    scope,
                    key,
                    selected if replacement is not None else boundary,
                ),
            )
            result = campaigns.view(state, lines=self.lines)
        if current.get("notes") != state.get("notes"):
            self._party_facts(key, state, force=True)
        return result
