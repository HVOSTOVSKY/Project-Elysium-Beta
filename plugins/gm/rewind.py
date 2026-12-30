"""Six per-party restore points with monotonic revisions across branches."""

import json
import re
from contextlib import contextmanager
from contextvars import ContextVar

from ely.core.scope import current_scope

from . import campaigns, journal
from .saving import decode_world, saving

KEEP_SAVES = 6
_PENDING_MOVE = ContextVar("gm_pending_move", default=None)
KEEP_RECEIPTS = 64


def read_point(raw, current):
    """Read one predecessor without crossing a campaign lifetime or a broken link."""
    _, state = decode_world(raw)
    if state is None or state.get("mode") != "open":
        return None
    if any(state.get(k) != current.get(k) for k in ("seed", "created_at")):
        return None
    live, previous = current["history"], state["history"]
    if not live or len(previous) > journal.RECENT_TURNS:
        return None
    last = live[-1]["turn"]
    if state["turn"] >= last:
        return None
    # A move can have several fragments. Only its own fragments may disappear.
    retained = [row for row in live if row["turn"] != last]
    shared = previous[1:] if len(previous) == journal.RECENT_TURNS else previous
    return state if shared == retained else None


def _archive_matches(row, previous):
    """Compare the public fields saved by journal.save_overflow at the window edge."""
    if not previous:
        return row is None
    event = previous[0]
    if event["action"] == "gm_note" and "minute" not in event:
        return row is None
    if row is None or row[0] != event["turn"]:
        return False
    try:
        entry = json.loads(row[1].decode("utf-8"))
    except (ValueError, RecursionError):
        return False
    return (
        isinstance(entry, dict)
        and type(entry.get("turn")) is int
        and type(entry.get("minute", 0)) is int
        and isinstance(entry.get("actor", ""), str)
        and entry.get("spoken", False) is ("resolved" in event)
        and all(
            entry.get(key) == event.get(key)
            for key in ("turn", "action", "text", "actor", "minute")
        )
    )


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
            """SELECT r.revision, CAST(c.world AS BLOB), c.revision, j.turn IS NOT NULL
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
        revision, raw, turn, archived = row
        _, state = decode_world(raw, turn)
        if state is None:
            return None
        if archived or state.get("mode") != "open" or any(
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

    def _sync_focus(self, key, before, after):
        """Follow the selected character across renames, including multi-step undo."""
        old = before.get("heroes", {})
        new = after.get("heroes", {})
        if before["name"] == after["name"] and old.keys() == new.keys() and all(
            actor.get("player") == new[name].get("player") for name, actor in old.items()
        ):
            return

        # A name can change owners in one undo. Read seats before changing any of them.
        game = (current_scope(), key, before.get("created_at", 0))
        seats = self.db.execute(
            "SELECT channel,participant,hero FROM gm_player_focus "
            "WHERE scope=? AND campaign=? AND created=?", game,
        ).fetchall()
        for channel, participant, hero in seats:
            target = None
            if hero == before["name"] and not after.get("awaiting_hero"):
                target = after["name"]
            elif hero in old:
                player = old[hero].get("player")
                if player:
                    names = [name for name, h in new.items() if h.get("player") == player]
                    if len(names) == 1:
                        target = names[0]
                elif hero in new and not new[hero].get("player"):
                    target = hero
            if target == hero:
                continue
            address = (*game, channel, participant)
            if target is None:
                self.db.execute(
                    "DELETE FROM gm_player_focus WHERE scope=? AND campaign=? "
                    "AND created=? AND channel=? AND participant=?", address,
                )
            else:
                self.db.execute(
                    "UPDATE gm_player_focus SET hero=? WHERE scope=? AND campaign=? "
                    "AND created=? AND channel=? AND participant=?", (target, *address),
                )

    def remember_turn(self, key, before, after):
        revision = after["turn"]
        self._sync_focus(key, before, after)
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

    def _archive_overlaps(self, key, state):
        first = state["history"][0]["turn"] if state["history"] else 0
        return self.db.execute(
            "SELECT 1 FROM gm_journal WHERE scope=? AND campaign=? AND turn>=? LIMIT 1",
            (current_scope(), key, first),
        ).fetchone() is not None

    def _chain(self, key, current):
        if current.get("mode") != "open" or not current["history"]:
            return
        # An overlapping archive may belong to another branch.
        if self._archive_overlaps(key, current):
            return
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
            # journal.restore truncates the archive at the first restored ID.
            # Only one older ID may move back into the live window per undo.
            first = current["history"][0]["turn"]
            cutoff = prior["history"][0]["turn"] if prior["history"] else 0
            if cutoff < first:
                archived = self.db.execute(
                    """SELECT turn, CAST(entry AS BLOB) FROM gm_journal
                       WHERE scope=? AND campaign=? AND turn>=? AND turn<?
                       ORDER BY turn DESC LIMIT 1""",
                    (current_scope(), key, cutoff, first),
                ).fetchone()
                if not _archive_matches(archived, prior["history"]):
                    break
            yield revision, prior, current["history"][-1]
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

    def _check_branch(self, key, state, boundary, anchor, rewritten):
        # SQLite triggers can skip individual writes without raising. Check the
        # discarded suffix before committing the new world and its side tables.
        party = (current_scope(), key)
        revision = state["turn"]
        if self._archive_overlaps(key, state) or self.db.execute(
            "SELECT 1 FROM gm_dialogue WHERE scope=? AND campaign=? AND turn>? LIMIT 1",
            (*party, boundary),
        ).fetchone():
            raise ValueError("incomplete rewind")
        # The oldest retained point may have no predecessor to relink.
        if self.db.execute(
            "SELECT 1 FROM gm_snapshots WHERE scope=? AND campaign=? "
            "AND revision>=? AND revision<? LIMIT 1",
            (*party, anchor, revision),
        ).fetchone():
            raise ValueError("incomplete rewind")
        activity = self.db.execute(
            "SELECT revision FROM gm_activity WHERE scope=? AND campaign=? AND revision>? LIMIT 2",
            (*party, boundary),
        )
        if [row[0] for row in activity] != ([revision] if rewritten else []):
            raise ValueError("incomplete rewind")

    def rewind(self, key, revision, replacement=None, *, steps=1):
        if (
            type(steps) is not int
            or not 1 <= steps <= KEEP_SAVES
            or type(revision) is not int
        ):
            raise ValueError("invalid restore point")
        scope = current_scope()
        # Pin the same SQLite snapshot for validation and the conditional write.
        with saving(self.db, "gm.rewind"), self.db.savepoint():
            source, current = self._read_snapshot(key)
            if not current or current["turn"] != revision:
                raise ValueError("stale")
            chain = list(self._chain(key, current))
            if len(chain) < steps:
                raise ValueError("no matching snapshot")
            selected, state, last = chain[steps - 1]
            boundary = state["turn"]
            anchor = selected if replacement is not None else boundary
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
                (scope, key, anchor),
            )
            self._sync_focus(key, current, state)
            journal.restore(self.db, key, state)
            self.reviews.clear(key)
            self.capture_turn(key, before, state, boundary=boundary)
            if replacement is not None:
                self.track_turn(key, state["turn"])
            self.db.execute(
                "UPDATE gm_snapshots SET revision=? WHERE scope=? AND campaign=? AND revision=?",
                (state["turn"], scope, key, anchor),
            )
            self._check_branch(key, state, boundary, anchor, replacement is not None)
            result = campaigns.view(state, lines=self.lines)
        if current.get("notes") != state.get("notes"):
            self._party_facts(key, state, force=True)
        return result
