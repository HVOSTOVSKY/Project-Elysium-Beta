"""Local Steam library including additional storage volumes."""

import json
import re
import sqlite3
from contextlib import closing

from ely.core.game_journal import summaries
from ely.dependencies import compatibility, libraries, steam
from ely.kernel import Plugin, tool

from .journal import Journal


def _engine(folder, title):
    if not title or title in {".", ".."} or re.search(r"[\\/:\x00]", title):
        return ""
    parent = folder / "common"
    root = parent / title
    if parent.is_symlink() or root.is_symlink() or not root.is_dir():
        return ""
    entries = {item.name.casefold() for item in root.iterdir() if not item.is_symlink()}
    if "unityplayer.dll" in entries or "unityplayer.so" in entries:
        return "Unity"
    if "engine" in entries and any(x.endswith(".exe") for x in entries):
        return "Unreal Engine"
    if "project.godot" in entries or any(x.endswith(".pck") for x in entries):
        return "Godot"
    if "renpy" in entries and "game" in entries:
        return "Ren’Py"
    if {"www", "package.json"} <= entries:
        return "RPG Maker MV"
    return ""


class GameSmith(Journal, Plugin):
    def setup(self, ctx):
        self.app = None
        self.root = steam(ctx.cfg.raw_sections.get("gamesmith", {}).get("root", ""))
        if not self.root or not compatibility(self.root):
            raise ValueError("Steam runtime unavailable")

        self.locale = getattr(ctx.cfg, "locale", "en")
        self.home = getattr(getattr(ctx.cfg, "paths", None), "home", None)
        if self.home is None:
            return
        self.home.mkdir(parents=True, exist_ok=True)
        self.setup_journal(
            ctx.cfg.paths.home, ctx.cfg.raw_sections.get("gamesmith", {})
        )

    def teardown(self):
        if hasattr(self, "closed"):
            self.stop()

    def entries(self, query=""):
        games = {}
        for folder in libraries(self.root):
            for path in sorted(folder.glob("appmanifest_*.acf")):
                try:
                    if (
                        path.is_symlink()
                        or not path.is_file()
                        or path.stat().st_size > 2_000_000
                    ):
                        continue
                    fields = dict(
                        re.findall(
                            r'"(appid|name|installdir|LastPlayed|SizeOnDisk)"\s*"([^"]+)"',
                            path.read_text(encoding="utf8", errors="replace"),
                        )
                    )
                    title, appid = (
                        fields.get("name", "").strip(),
                        fields.get("appid", ""),
                    )
                    if (
                        not title
                        or not re.fullmatch("[0-9]{1,10}", appid)
                        or path.name != f"appmanifest_{appid}.acf"
                        or query.casefold() not in title.casefold()
                        and query != appid
                    ):
                        continue
                    entry = {
                        "key": "steam:" + appid,
                        "appid": appid,
                        "name": title,
                        "source": "Steam",
                        "run": "steam",
                        "engine": _engine(folder, fields.get("installdir", "")),
                    }
                    for key, source in (
                        ("last_played", "LastPlayed"),
                        ("bytes", "SizeOnDisk"),
                    ):
                        raw = fields.get(source, "")
                        entry[key] = int(raw) if re.fullmatch("[0-9]{1,18}", raw) else 0
                    leaf = fields.get("installdir", "")
                    if not leaf:
                        entry["available"] = False
                        games[appid] = (entry, None)
                        continue
                    if leaf in (".", "..") or re.search(r"[\\/:\x00]", leaf):
                        continue
                    directory = folder / "common" / leaf
                    if (
                        not directory.is_dir()
                        or directory.resolve() != folder.resolve() / "common" / leaf
                    ):
                        continue
                    games[appid] = (entry, directory)
                except OSError:
                    continue
        return sorted(games.values(), key=lambda pair: pair[0]["name"].casefold())

    def cards(self, query=""):
        if self.home is None:
            return [c for c, _ in self.entries(query)]
        result = []
        entries = self.entries(query)
        with closing(sqlite3.connect(self.database.as_uri(), uri=True)) as db:
            stats = summaries(db, self._records(db, entries))
            groups = {
                k: json.loads(raw)["mods"]
                for k, raw in db.execute("SELECT game,setup FROM packs")
            }
        for card, _ in entries:
            key = card["key"]
            summary = stats.get(key, {})
            card["launches"] = summary.get("launches", 0)
            card["minutes"] = round(summary.get("seconds", 0) / 60)
            card["last_played"] = max(card["last_played"], summary.get("last") or 0)
            if summary.get("notes"):
                card.update(notes=summary["notes"], last_note=summary["last_note"])
            mods = groups.get(key, [])
            card.update(mods=len(mods), mods_on=sum(m["enabled"] for m in mods))
            result.append(card)
        return result

    def suggest(self, mood, minutes, limit):
        cards = self.cards()
        tokens = mood.casefold().split()
        for card in cards:
            usual = card["minutes"] // max(1, card["launches"])
            fits = not minutes or usual <= minutes
            kind = (
                "continue"
                if card.get("notes")
                else "return"
                if card["launches"]
                else "new"
            )
            card.update(
                fits=fits,
                kind=kind,
                usual_minutes=usual,
                why=card.get("last_note") or card["engine"] or card["source"],
            )

        def rank(row):
            fields = " ".join([row["name"], row["why"], row["engine"]]).casefold()
            return (
                sum(t in fields for t in tokens),
                row["fits"],
                bool(row.get("notes")),
                row["last_played"],
            )

        return sorted(cards, key=rank, reverse=True)[: max(1, min(30, limit))]

    def open_launcher(self, query):
        import subprocess
        import sys
        import threading

        from ely.workstation import game_bridge, game_launcher_env

        if query:
            from .cli import resolve

            query = resolve(self, query)
        launcher = self.home / "run.py"
        if not launcher.is_file():
            raise ValueError("Run GameSmith from the source directory")
        child = subprocess.Popen(
            [sys.executable, str(launcher), "gamesmith", "ui", "--select=" + query],
            env=game_launcher_env(self.home, bridge=game_bridge(self.app)),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            if child.wait(timeout=0.3):
                raise ValueError("GameSmith failed to start")
        except subprocess.TimeoutExpired:
            threading.Thread(target=child.wait, daemon=True).start()
        return "GameSmith"

    def panel(self, view, query=""):
        if view in {"library", "cards"}:
            return {"cards": self.cards(query)}
        if view == "detail":
            return self.detail(query)
        raise ValueError("Для этого раздела подключите отдельный GameSmith")

    @tool(
        "List installed Steam games, optionally matching a title. Read only.", core=True
    )
    def steam_games(self, query: str = "") -> str:
        from ely.core.scope import current_role

        if current_role() != "admin":
            raise ValueError("Owner access required")
        return json.dumps(
            {row["appid"]: row["name"] for row in self.cards(query)},
            ensure_ascii=False,
            sort_keys=True,
        )
