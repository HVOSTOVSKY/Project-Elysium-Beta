"""Durable per-party frame queue. Rendering holds no campaign or database lock."""

import json
import logging
import secrets
import threading
import time
from pathlib import Path

from ely.core.personal import owner_chat_id
from ely.core.scope import current_role, current_scope, reset_scope, set_scope

from . import keyart
from .saving import _finite, _unique_fields

log = logging.getLogger(__name__)
IDLE_SECONDS = 600
MODES = ("off", "idle", "now")


def _read_album(raw):
    """Distinguish missing artwork from a record that must not be overwritten."""
    try:
        source = raw.decode("utf-8") if isinstance(raw, bytes) else raw
        data = json.loads(
            source, parse_float=_finite, parse_constant=_finite, object_pairs_hook=_unique_fields
        )
        # Escaped surrogate pairs are valid, but a lone surrogate would break a later save.
        if "\\ud" in source or "\\uD" in source:
            json.dumps(data, ensure_ascii=False).encode("utf-8")
    except (ValueError, TypeError, RecursionError, OverflowError):
        return None
    if data == {}:
        return data
    if not isinstance(data, dict) or data.get("mode") not in MODES:
        return None
    for field in ("last", "waiting_turn"):
        if field in data and type(data[field]) is not int:
            return None
    if "queue" not in data and ("waiting_turn" in data or data.get("deferred_scenes")):
        return None
    due = data.get("due", 0)
    if type(due) not in (float, int) or not 0 <= due <= 253402300799:
        return None
    for group in ("queue", "deferred_scenes", "drawn"):
        frames = data.get(group, [])
        if not isinstance(frames, list):
            return None
        extra = ("file",) if group == "drawn" else ("anchor", "prompt")
        for frame in frames:
            if not isinstance(frame, dict) or not isinstance(frame.get("identity"), list):
                return None
            if type(frame.get("turn")) is not int or type(frame.get("seed")) is not int:
                return None
            if not all(isinstance(frame.get(k), str) for k in ("id", "who", "place", *extra)):
                return None
    # Completion removes jobs by ID. Ambiguous IDs would drop unfinished frames.
    queue = data.get("queue", [])
    if len({frame["id"] for frame in queue}) != len(queue):
        return None
    return data


def _hold_scene(data, state, *, finishing=False):
    """Older failed batches could store the pending scene without its marker."""
    if not state or not (finishing or state.get("pending_scene")):
        return
    if any(not f["who"] and f["turn"] == state["turn"] for f in data.get("queue", ())):
        data["waiting_turn"] = state["turn"]


def _ready_frames(data):
    """Keep the provisional scene out of portrait and manual batches."""
    waiting = data.get("waiting_turn")
    only = data.get("only")
    return [
        frame
        for frame in data.get("queue", ())
        if (not only or frame["id"] == only)
        and (waiting is None or frame["who"] or frame["turn"] != waiting)
    ]


class Album:
    def setup_album(self):
        self._album_lock = threading.Lock()
        self._album_worker = None
        self._album_claim = None
        self._album_stop = threading.Event()
        self._album_signal = threading.Event()
        self.db.execute("""CREATE TABLE IF NOT EXISTS gm_album(
            scope TEXT, campaign TEXT, data TEXT NOT NULL, due REAL,
            PRIMARY KEY(scope,campaign))""")

    def _stop_album(self):
        with self._album_lock:
            self._album_stop.set()
            self._album_signal.set()
            worker = self._album_worker
            claim = self._album_claim
        if worker and worker is not threading.current_thread():
            worker.join(timeout=2)
        if claim:
            scope, key, lease = claim
            token = set_scope(scope)
            try:
                with self.db.transaction("gm.frames.interrupt"):
                    self.db.execute(
                        "UPDATE gm_album SET due=due WHERE scope=? AND campaign=?", (scope, key)
                    )
                    data = self._album(key)
                    if data and data.get("lease") == lease:
                        data.pop("lease")
                        data.pop("only", None)
                        data.pop("due", None)
                        data["failed"] = True
                        self._save_album(key, data)
            finally:
                reset_scope(token)

    def _studio(self):
        entry = self.app.registry.plugins.get("imagegen") if self.app else None
        studio = entry.instance if entry else None
        return studio if callable(getattr(studio, "draw_album", None)) else None

    def _allowed(self, scope):
        if not self.app:
            return False
        web = self.app.registry.plugins.get("local_web")
        if not web or getattr(web.instance, "role", "") != "admin":
            return False
        if scope == "default":
            return True
        tg = self.app.registry.plugins.get("telegram")
        bot = tg.instance if tg else None
        owner = owner_chat_id(bot)
        return bool(
            owner and scope == f"telegram:{owner}" and bot.role_of(owner) == "admin"
        )

    def _album(self, key):
        row = self.db.execute(
            "SELECT CAST(data AS BLOB) FROM gm_album WHERE scope=? AND campaign=?",
            (current_scope(), key),
        ).fetchone()
        return _read_album(row[0]) if row else {}

    def _save_album(self, key, data):
        due = data.get("due") if _ready_frames(data) else None
        if due is None:
            data.pop("due", None)
        self.db.execute(
            """INSERT INTO gm_album VALUES(?,?,?,?) ON CONFLICT(scope,campaign)
            DO UPDATE SET data=excluded.data, due=excluded.due""",
            (current_scope(), key, json.dumps(data, ensure_ascii=False), due),
        )
        if due is not None:
            self._wake_album()

    def album_view(self, key):
        if (
            current_role() != "admin"
            or not self._allowed(current_scope())
            or not self._studio()
        ):
            return None
        record = self._album(key)
        data = record or {}
        labels = self.lines["album"]
        unavailable = data.get("due") is not None and self._wake_album() is False
        busy = not unavailable and (
            bool(data.get("lease")) or data.get("due", float("inf")) <= time.time()
        )
        status = "failed" if unavailable or data.get("failed") else "busy" if busy else ""
        return {
            **{
                k: labels[k]
                for k in (
                    "title",
                    "draw",
                    "portrait_label",
                    "scene_label",
                    "open",
                    "refresh",
                )
            },
            "mode": labels[data.get("mode", "off")],
            "status": labels["unreadable"] if record is None else labels.get(status, ""),
            "busy": busy,
            "queue": len(data.get("queue", [])),
            "frames": keyart.gallery(data, Path(self.ctx.home) / "imagegen" / "out"),
        }

    def album_action(self, key, action, revision, who):
        if not self._studio():
            return {"error": "offline"}
        if current_role() != "admin" or not self._allowed(current_scope()):
            return {"error": "denied"}
        with self.db.transaction("gm.album"):
            self.db.execute(
                "UPDATE gm_album SET due=due WHERE scope=? AND campaign=?",
                (current_scope(), key),
            )
            state = self._read(key)
            if not state or state.get("mode") != "open" or state.get("awaiting_hero"):
                return {"error": "missing"}
            if state["turn"] != revision:
                return {"error": "stale"}
            if not isinstance(who, str) or who and who not in keyart.actors(state):
                return {"error": "invalid"}
            data = self._album(key)
            if data is None:
                return {"error": self.lines["album"]["unreadable"]}
            _hold_scene(data, state)
            mode = data.setdefault("mode", "off")
            if action != "keyart" and data.get("lease"):
                return {"error": self.lines["album"]["busy"]}
            data.pop("failed", None)
            data.pop("lease", None)
            data.pop("only", None)
            result = "busy"
            if action == "keyart":
                result = data["mode"] = MODES[(MODES.index(mode) + 1) % len(MODES)]
                data.pop("due", None)
                if result == "off":
                    data.pop("deferred_scenes", None)
                    if "waiting_turn" in data:
                        data["queue"] = _ready_frames(data)
                        data.pop("waiting_turn")
                else:
                    data["due"] = time.time() + (
                        IDLE_SECONDS if result == "idle" else 0
                    )
            elif action in ("portrait", "scene_frame"):
                if action == "scene_frame" and state.get("pending_scene"):
                    return {"error": self.lines["album"]["busy"]}
                name = (who or state["name"]) if action == "portrait" else ""
                keyart.enqueue(data, state, name)
                data["only"] = data["queue"][-1]["id"]
                data["due"] = time.time()
            elif action == "keyart_draw" and data.get("queue"):
                if not _ready_frames(data):
                    return {"error": self.lines["album"]["busy"]}
                data["due"] = time.time()
            else:
                return {"error": "empty"}
            self._save_album(key, data)
            return {"result": self.lines["album"][result]}

    def _defer_scene(self, key, data, state, boundary):
        """Only a matching undo can bring a superseded draft back to the queue."""
        drafts = data.pop("deferred_scenes", [])
        waiting = data.pop("waiting_turn", None)
        if waiting is not None:
            drafts.extend(
                f for f in data["queue"] if not f["who"] and f["turn"] == waiting
            )
            data["queue"] = [
                f for f in data["queue"] if f["who"] or f["turn"] != waiting
            ]
        if not drafts or data["mode"] == "off":
            return
        if boundary is not None and state.get("pending_scene"):
            data["queue"].extend(f for f in drafts if f["turn"] == boundary)
        saved = {
            row[0]
            for row in self.db.execute(
                """SELECT json_extract(world,'$.pending_scene.turn') FROM gm_snapshots
                   WHERE scope=? AND campaign=? AND json_valid(world)""",
                (current_scope(), key),
            )
        }
        if retained := [f for f in drafts if f["turn"] in saved]:
            data["deferred_scenes"] = retained

    def capture_turn(self, key, before, state, *, boundary=None):
        data = self._album(key)
        if not data:
            return
        data.pop("lease", None)
        data.pop("only", None)
        data.pop("due", None)
        if boundary is None:
            _hold_scene(data, before)
        self._defer_scene(key, data, state, boundary)
        if boundary is not None:
            for field in ("queue", "drawn"):
                data[field] = [f for f in data.get(field, []) if f["turn"] <= boundary]
            if before is None and state.get("pending_scene"):
                for frame in data.get("queue", ()):
                    if not frame["who"] and frame["turn"] == boundary:
                        frame["turn"] = state["turn"]
            data["place"] = state["location"]
            data["last"] = min(boundary, data.get("last", 0))
            data["started"] = bool(data["queue"] or data["drawn"])
        if data["mode"] != "off" and before is not None:
            try:
                keyart.capture(data, before, state)
            except (KeyError, TypeError, ValueError, AttributeError):
                log.warning("Skipped incompatible campaign frame")
                data["failed"] = True
        if data["mode"] != "off":
            _hold_scene(data, state)
            if "waiting_turn" not in data and not data.get("failed"):
                data["due"] = time.time() + (
                    IDLE_SECONDS if data["mode"] == "idle" else 0
                )
        self._save_album(key, data)

    def finish_capture(self, key, state):
        """Release the pending scene only after the matching narration was saved."""
        data = self._album(key)
        if not data:
            return
        _hold_scene(data, state, finishing=True)
        if data.get("waiting_turn") != state["turn"]:
            return
        data.pop("waiting_turn")
        for frame in list(data["queue"]):
            if not frame["who"] and frame["turn"] == state["turn"]:
                try:
                    frame.update(
                        keyart.compose_frame(state, direction=frame.get("reason", ""))
                    )
                except (KeyError, TypeError, ValueError, AttributeError):
                    log.warning("Skipped invalid scene after narration")
                    data["queue"].remove(frame)
                    data["failed"] = True
                else:
                    if not data.get("lease") and not data.get("failed"):
                        data["due"] = time.time() + (
                            IDLE_SECONDS if data["mode"] == "idle" else 0
                        )
        self._save_album(key, data)

    def _wake_album(self) -> bool:
        with self._album_lock:
            if self._album_stop.is_set():
                return False
            self._album_signal.set()
            if not self._album_worker or not self._album_worker.is_alive():
                worker = threading.Thread(
                    target=self._run_album, daemon=True, name="ely-gm-album"
                )
                try:
                    worker.start()
                except RuntimeError as exc:
                    self._album_worker = None
                    log.warning("Album queue could not start (%s)", type(exc).__name__)
                    return False
                self._album_worker = worker
            return True

    def _run_album(self):
        while not self._album_stop.is_set():
            self._album_signal.clear()
            if self._album_stop.is_set():
                break
            try:
                row = self.db.execute(
                    "SELECT scope,campaign,due FROM gm_album WHERE due IS NOT NULL ORDER BY due LIMIT 1"
                ).fetchone()
                if not row or row[2] > time.time():
                    self._album_signal.wait(
                        max(0, row[2] - time.time()) if row else None
                    )
                    continue
                token = set_scope(row[0])
                try:
                    self._draw_batch(row[1])
                    with self._album_lock:
                        self._album_claim = None
                finally:
                    reset_scope(token)
            except Exception:
                log.exception("Cannot process campaign album")
                self._album_stop.wait(10)

    def _draw_batch(self, key):
        ctx = self.ctx
        if ctx is None or self._album_stop.is_set():
            return
        scope = current_scope()
        lease = secrets.token_hex(16)
        with self.db.transaction("gm.frames.claim"):
            with self._album_lock:
                if self._album_stop.is_set():
                    return
                self._album_claim = scope, key, lease
            changed = self.db.execute(
                "UPDATE gm_album SET due=NULL WHERE scope=? AND campaign=? AND due<=?",
                (scope, key, time.time()),
            )
            if not changed.rowcount:
                return
            data = self._album(key)
            if data is None:
                # Commit the cleared due time without changing the unreadable payload.
                log.warning("Skipped unreadable campaign album")
                return
            studio = self._studio()
            state = self._read(key) if studio and self._allowed(scope) else None
            if not state:
                data.pop("lease", None)
                data.pop("due", None)
                data["failed"] = True
                self._save_album(key, data)
                return
            _hold_scene(data, state)
            frames = _ready_frames(data)
            if not frames:
                data.pop("lease", None)
                data.pop("only", None)
                data.pop("due", None)
                self._save_album(key, data)
                return
            data.update(lease=lease, due=time.time() + 3600)
            self._save_album(key, data)

        def cancelled():
            return (
                self._album_stop.is_set()
                or self.ctx is not ctx
                or self._studio() is not studio
                or not self._allowed(scope)
                or (self._album(key) or {}).get("lease") != lease
            )

        done = []
        root = Path(ctx.home) / "imagegen" / "out"
        try:
            jobs = list(keyart.with_references(data, frames, root))
            if not cancelled():
                studio.draw_album(scope, jobs, cancelled, done)
        except Exception:
            log.exception("Imagine failed to draw campaign frames")
        if self.ctx is not ctx or self._album_stop.is_set():
            return
        with self.db.transaction("gm.frames.finish"):
            self.db.execute(
                "UPDATE gm_album SET due=due WHERE scope=? AND campaign=?", (scope, key)
            )
            data = self._album(key)
            if not data or data.get("lease") != lease:
                return
            data.pop("lease")
            data.pop("only", None)
            data.pop("due", None)
            saved = set()
            if self._studio() is studio and self._allowed(scope):
                for frame, filename in done:
                    name = keyart.output(root, filename)
                    if name:
                        card = {
                            k: frame[k]
                            for k in ("id", "turn", "who", "place", "identity", "seed")
                        }
                        data.setdefault("drawn", []).append({**card, "file": name})
                        saved.add(frame["id"])
            data["drawn"] = data.get("drawn", [])[-keyart.DRAWN_MAX :]
            data["queue"] = [f for f in data["queue"] if f["id"] not in saved]
            if len(saved) != len(frames):
                data["failed"] = True
            elif data["queue"] and data.get("mode") != "off":
                data["due"] = time.time() + (
                    IDLE_SECONDS if data["mode"] == "idle" else 0
                )
            self._save_album(key, data)
