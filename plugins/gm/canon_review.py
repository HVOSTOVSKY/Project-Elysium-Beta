"""Check published scenes in the background without holding the turn transaction."""

import json
import logging
import threading
import time
from contextvars import copy_context

from ely.core.scope import current_scope

from . import chronicle, continuity, daily
from .campaigns import Party, text
from .saving import decode_world, json_write, saving

log = logging.getLogger(__name__)


def evidence(state):
    actor = state["history"][-1].get("actor", state["name"])
    hero = state if actor == state["name"] else state.get("heroes", {}).get(actor, {})
    facts = [row["text"] for row in daily.lore(state) if row["status"] == "confirmed"]
    facts.extend(
        (
            state.get("world"),
            state.get("premise"),
            state.get("objective"),
            hero.get("backstory"),
        )
    )
    facts.extend(chronicle.recent(Party(state), 12, for_player=True))
    return list(
        dict.fromkeys(
            x
            for x in facts
            if isinstance(x, str) and x and not x.startswith(("{", "["))
        )
    )[-30:]


class Reviews:
    def __init__(self, game):
        self.game = game
        self.db = game.db
        self.lock = threading.Lock()
        self.tasks = {}
        self.worker = None
        self.active = None
        self.closed = False
        self.db.execute("""CREATE TABLE IF NOT EXISTS gm_canon_review(
            scope TEXT, campaign TEXT, revision INTEGER, items TEXT NOT NULL, prose_length INTEGER NOT NULL,
            PRIMARY KEY(scope,campaign))""")
        self.db.execute("""CREATE TRIGGER IF NOT EXISTS gm_clear_review
            AFTER DELETE ON gm_campaign BEGIN
            DELETE FROM gm_canon_review WHERE scope=OLD.scope AND campaign=OLD.campaign;
            END""")

    def close(self):
        with self.lock:
            self.closed = True
            self.tasks.clear()
            if self.active:
                self.active[1].set()
            worker = self.worker
        if worker and worker is not threading.current_thread():
            worker.join(timeout=2)

    def schedule(self, key, state, world, prose):
        token = (current_scope(), key, state["turn"])
        said = state["history"][-1].get("action", "")
        with self.lock:
            if self.closed:
                return
            if self.active and self.active[0][:2] == token[:2]:
                self.active[1].set()
            self.tasks.pop(token[:2], None)
            if not continuity.needs(prose, said):
                return
            self.tasks[token[:2]] = (copy_context(), token, world, prose)
            if not self.worker:
                worker = threading.Thread(target=self.run, name="gm-review", daemon=True)
                try:
                    worker.start()
                except RuntimeError as exc:
                    self.tasks.pop(token[:2], None)
                    log.warning("Game continuity check could not start (%s)", type(exc).__name__)
                else:
                    self.worker = worker

    def run(self):
        while True:
            with self.lock:
                if not self.tasks or self.closed:
                    self.worker = None
                    return
                ctx, token, world, prose = self.tasks.pop(next(iter(self.tasks)))
                abort = threading.Event()
                self.active = (token, abort)
            try:
                ctx.run(self.check, token, world, prose, abort)
            except Exception as exc:
                log.warning("Game continuity check failed (%s)", type(exc).__name__)
            finally:
                with self.lock:
                    self.active = None

    def check(self, token, world, prose, abort):
        from .director import structured

        if abort.is_set() or not self.db.execute(
            "SELECT 1 FROM gm_campaign WHERE scope=? AND campaign=? AND revision=? AND world=?",
            (*token, world),
        ).fetchone():
            return
        facts = evidence(json.loads(world))
        if not facts or abort.is_set():
            return
        result = structured(
            self.game.ctx,
            continuity.ASK,
            {"facts": facts, "narration": prose},
            continuity.SCHEMA,
            on_delta=lambda *_: None,
            abort=abort,
            deadline=time.monotonic() + 40,
        )
        items = [
            {"quote": quote, "fact": fact}
            for quote, fact in continuity.found(prose, result)
            if any(fact in line for line in facts)
        ]
        if abort.is_set() or not items:
            return
        with saving(self.db, "gm.review"):
            if (
                abort.is_set()
                or not self.db.execute(
                    """SELECT 1 FROM gm_campaign WHERE scope=? AND campaign=? AND revision=? AND world=?""",
                    (*token, world),
                ).fetchone()
            ):
                return
            self.db.execute(
                "INSERT OR REPLACE INTO gm_canon_review VALUES(?,?,?,?,?)",
                (*token, json.dumps(items), len(prose)),
            )

        if not abort.is_set() and (bus := getattr(self.game.ctx, "bus", None)):
            bus.emit(
                "gm.canon_notice", scope=token[0], campaign=token[1], revision=token[2]
            )

    def warning(self, items):
        labels = self.game.lines["continuity"]
        lines = [labels["title"]]
        for item in items:
            lines.extend((f"«{item['quote']}»", f"{labels['fact']} · {item['fact']}"))
        return {
            "items": items,
            "rewrite": labels["rewrite"],
            "message": "\n".join(lines),
        }

    def view(self, key, state):
        if not state.get("narration"):
            return {}
        token = (current_scope(), key, state["turn"])
        with self.lock:
            pending = self.tasks.get(token[:2])
            busy = (pending and pending[1] == token) or (
                self.active and self.active[0] == token
            )
        row = self.db.execute(
            "SELECT items FROM gm_canon_review WHERE scope=? AND campaign=? AND revision=?",
            token,
        ).fetchone()
        if row:
            return {"canon_warning": self.warning(json.loads(row[0]))}
        return {"checking_canon": True} if busy else {}

    def clear(self, key):
        self.db.execute(
            "DELETE FROM gm_canon_review WHERE scope=? AND campaign=?",
            (current_scope(), key),
        )

    def direct(self, key, story, rewrite):
        row = self.db.execute(
            """SELECT revision, items FROM gm_canon_review
               WHERE scope=? AND campaign=? AND revision<=?""",
            (current_scope(), key, story["turn"]),
        ).fetchone()
        if not row:
            return
        state = self.game._read(key)
        if not state or state["turn"] != story["turn"]:
            return
        facts = evidence(state)
        current = [
            item
            for item in json.loads(row[1])
            if any(item["fact"] in line for line in facts)
        ]
        if not current:
            return
        story["canon_correction"] = current
        for record in story.get("history", []):
            if record.get("turn") == row[0]:
                record.pop("text", None)
        if rewrite:
            story["rewrite_scene"] = True

    @json_write
    def rewrite(self, key, revision, *, preview=None):
        from .plugin import card

        game = self.game
        if not isinstance(key, str) or type(revision) is not int:
            return text({"error": "invalid"})
        token = (current_scope(), key, revision)
        with game._scene_lock:
            if self.closed:
                return text({"error": "offline"})
            if token in game._scenes_running:
                return text({"error": "stale"})
            game._scenes_running.add(token)
        try:
            row = self.db.execute(
                """SELECT CAST(c.world AS BLOB),r.items,r.prose_length FROM gm_campaign c
                   JOIN gm_canon_review r USING(scope,campaign,revision)
                   WHERE c.scope=? AND c.campaign=? AND c.revision=?""",
                token,
            ).fetchone()
            if not row:
                return text({"error": "stale"})
            raw, items, size = row
            world, state = decode_world(raw, revision)
            if state is None:
                return text({"error": "invalid"})
            if not state.get("narration") or not state.get("history"):
                return text({"error": "stale"})
            result = json.loads(
                game._narrate(key, preview, expected=revision, expected_world=world, rewrite=True)
            )
            if self.closed:
                return text({"error": "offline"})
            if "error" in result:
                return text(result)
            prose = result["narration"]
            if any(hit["quote"] in prose for hit in json.loads(items)):
                return text({"error": "invalid"})
            state["narration"] = prose + state["narration"][size:]
            state["history"][-1]["text"] = state["narration"]
            state.pop("choices", None)
            if result.get("choices") and not state.get("ended"):
                state["choices"] = result["choices"]
            saved = text(state)
            if len(saved) > 500000:
                return text({"error": "invalid"})
            with saving(self.db, "gm.rewrite"):
                if not self.db.execute(
                    """UPDATE gm_campaign SET world=?
                       WHERE scope=? AND campaign=? AND revision=? AND world=?""",
                    (saved, *token, world),
                ).rowcount:
                    return text({"error": "stale"})
                game._clear_scene_proposals(key)
                self.clear(key)
            self.schedule(key, state, saved, prose)
            state.update(self.view(key, state))
            return card(state, game.lines)
        finally:
            with game._scene_lock:
                game._scenes_running.discard(token)
