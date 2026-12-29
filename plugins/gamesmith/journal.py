"""Steam launch requests, observed sessions and local progress notes."""

import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import closing
from pathlib import Path

from ely.core.game_journal import records

from . import packs


def _seconds(started, finished, state):
    if finished is None:
        finished = time.time() if state == "running" else started
    return max(0, finished - started)


class Journal:
    def setup_journal(self, home, options):
        self.database = home / "gamesmith.sqlite"
        self.assets = {str(v) for v in options.get("assets", []) if str(v).isdigit()}
        self.closed = threading.Event()
        self.monitor = None
        self.lock = threading.Lock()
        with closing(sqlite3.connect(self.database)) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS journal(game TEXT,created REAL,text TEXT);
                CREATE TABLE IF NOT EXISTS play(game TEXT,started REAL,state TEXT,updated REAL);
                CREATE UNIQUE INDEX IF NOT EXISTS active_play ON play(game)
                    WHERE state IN ('running','starting');
                CREATE TABLE IF NOT EXISTS packs(game TEXT PRIMARY KEY,setup TEXT);
                CREATE TABLE IF NOT EXISTS assets(digest TEXT PRIMARY KEY,body BLOB);
            """)
            if db.execute(
                "SELECT 1 FROM play WHERE state IN ('running','starting')"
            ).fetchone():
                self.watch()

    def stop(self):
        self.closed.set()
        if self.monitor:
            self.monitor.join(timeout=3)

    def watch(self):
        def poll():
            while not self.closed.wait(3):
                try:
                    self.observe()
                except (OSError, sqlite3.Error):
                    continue

        with self.lock:
            if not self.monitor or not self.monitor.is_alive():
                self.monitor = threading.Thread(
                    target=poll, daemon=True, name="game-sessions"
                )
                self.monitor.start()

    def running(self, directory):
        try:
            import psutil
        except ImportError:
            return None
        for process in psutil.process_iter(["exe"]):
            exe = process.info["exe"]
            if exe and Path(exe).is_relative_to(directory):
                return True
        return False

    def observe(self):
        with closing(sqlite3.connect(self.database)) as db, db:
            active = db.execute(
                "SELECT game,started,state,updated FROM play WHERE state IN ('running','starting')"
            ).fetchall()
            if not active:
                return
            paths = {card["key"]: folder for card, folder in self.entries()}
            for key, started, state, updated in active:
                live = self.running(paths[key]) if paths.get(key) is not None else False
                now = time.time()
                if live:
                    status = "running"
                elif live is False and state == "running":
                    status = "ended"
                    now = min(now, updated + 3)
                elif now - updated >= 120:
                    status = "interrupted"
                    now = updated
                else:
                    continue
                db.execute(
                    "UPDATE play SET state=?,updated=? WHERE game=? AND started=? AND updated=?",
                    (status, now, key, started, updated),
                )

    def launch(self, appid):
        if not appid.isascii() or not appid.isdecimal():
            raise ValueError("Invalid Steam app ID")
        url = "steam://run/" + appid
        if sys.platform == "win32":
            os.startfile(url)
            return
        if sys.platform == "darwin":
            cmd = ["open", url]
        elif shutil.which("steam"):
            cmd = ["steam", "-applaunch", appid]
        else:
            cmd = ["xdg-open", url]
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        threading.Thread(target=proc.wait, daemon=True).start()

    def lookup(self, query):
        for card, folder in self.entries(query.removeprefix("steam:")):
            if card["key"] == query and folder is not None:
                return card, folder
        raise ValueError("Game is not installed")

    def _records(self, db, entries):
        folder = self.database.parent / "gamesmith"
        state = folder / "state"
        peer = (
            None
            if folder.is_symlink() or state.is_symlink()
            else state / "sessions.sqlite3"
        )
        games = ((card["key"], path, card["name"]) for card, path in entries)
        return records(db, peer, games, launcher=False)

    def recent(self, query, limit, *, notes=False, active=False):
        entries = self.entries(query.removeprefix("steam:"))
        cards = {
            c["key"]: c["name"]
            for c, _ in entries
            if not query.startswith("steam:") or c["key"] == query
        }
        history = []
        with closing(sqlite3.connect(self.database.as_uri(), uri=True)) as db:
            data = self._records(db, entries)
            if notes:
                rows = db.execute(
                    f"SELECT root,text,created FROM ({data.notes}) ORDER BY created DESC, abs(id) DESC, id DESC"
                )
            else:
                rows = db.execute(
                    f"SELECT root,state,started,finished FROM ({data.sessions}) ORDER BY started DESC, id DESC"
                )
            for key, body, at, *extra in rows:
                if key not in cards:
                    continue
                if notes:
                    row = {"text": body, "created": at}
                else:
                    if active and body not in ("starting", "running"):
                        continue
                    row = {
                        "state": body,
                        "started": at,
                        "duration_seconds": int(_seconds(at, extra[0], body)),
                    }
                history.append({"name": cards[key], **row})
                if len(history) >= max(1, min(limit, 100)):
                    break
        return history

    def detail(self, key):
        card, folder = self.lookup(key)
        with closing(sqlite3.connect(self.database.as_uri(), uri=True)) as db:
            data = self._records(db, [(card, folder)])
            notes = [
                {"created": at, "text": text}
                for at, text in db.execute(
                    f"SELECT created,text FROM ({data.notes}) WHERE root=? "
                    "ORDER BY created DESC, abs(id) DESC, id DESC LIMIT 50",
                    (key,),
                )
            ]
            sessions = [
                {
                    "started": at,
                    "state": status,
                    "minutes": round(_seconds(at, updated, status) / 60),
                }
                for at, status, updated in db.execute(
                    f"SELECT started,state,finished FROM ({data.sessions}) WHERE root=? "
                    "ORDER BY started DESC, id DESC LIMIT 30",
                    (key,),
                )
            ]
            assets = packs.summary(packs.state(db, key))
        return {
            **card,
            **assets,
            "launch": [{"what": "Steam", "why": card["name"]}],
            "notes": notes,
            "warnings": [],
            "sessions": sessions,
            "locked": card["appid"] not in self.assets,
        }

    def control(self, op, key, arg=""):
        card, folder = self.lookup(key)
        if not isinstance(arg, str) or len(arg) > 5000:
            raise ValueError("Invalid request")
        with closing(sqlite3.connect(self.database, timeout=8)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            active = db.execute(
                "SELECT 1 FROM play WHERE game=? AND state IN ('starting','running')",
                (key,),
            ).fetchone()
            if op == "note":
                if not arg.strip() or len(arg) > 700:
                    raise ValueError("Invalid note")
                db.execute(
                    "INSERT INTO journal VALUES(?,?,?)", (key, time.time(), arg.strip())
                )
            elif active:
                raise ValueError("Session already active")
            elif op == "play":
                if self.running(folder):
                    raise ValueError("Already running")
                now = time.time()
                db.execute(
                    "INSERT INTO play VALUES(?,?,?,?)", (key, now, "starting", now)
                )
                self.launch(card["appid"])
                db.commit()
                self.watch()
            elif card["appid"] not in self.assets:
                raise ValueError("Asset packs require opt-in")
            elif op == "mod_inspect":
                return {"plan": packs.read_pack(arg)[1]}
            else:
                if self.running(folder):
                    raise ValueError("Game is running")
                packs.update(db, key, folder, op, arg)
        return self.detail(key)
