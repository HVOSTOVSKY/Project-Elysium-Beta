"""Read RSS and Atom feeds with the standard library."""
from __future__ import annotations

import email.utils
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from ely.kernel import Context, Manifest, Plugin, tool

from .topics import matches, words_for

RSS_LIMIT = 2_000_000


class RSSPlugin(Plugin):
    manifest = Manifest(name="rss", version="0.1.0", provides=["service:rss"])

    def setup(self, ctx: Context) -> None:
        self.ctx, self.log, self.app = ctx, ctx.log, None
        raw = getattr(ctx.cfg, "rss", None) or {}
        self.feeds = raw.get("feeds", [])
        self.keywords = [str(x).lower() for x in raw.get("keywords", [])]
        self.timeout = float(raw.get("timeout_sec", 15))
        ctx.store.db.execute("CREATE TABLE IF NOT EXISTS rss_seen (link TEXT PRIMARY KEY, seen REAL)")
        ctx.store.db.commit()

    def health(self) -> tuple[bool, str]:
        return True, f"лент: {len(self.feeds)}"

    def fetch(self, limit: int = 10, keywords: list[str] | None = None) -> list[dict]:
        raw = keywords if keywords is not None else self.keywords
        wanted = words_for(", ".join(str(word) for word in raw))

        def load(configured) -> tuple[list[str], list[dict]]:
            if isinstance(configured, str):
                url, local = configured, wanted
            elif isinstance(configured, dict):
                url = str(configured.get("url") or "")
                local = [str(x).lower() for x in configured.get("keywords", wanted)]
            else:
                return [], []
            if not url:
                return [], []
            try:
                request = urllib.request.Request(url, headers={"User-Agent": "Elysium/0.3 RSS"})
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    payload = response.read(RSS_LIMIT + 1)
                    if len(payload) > RSS_LIMIT:
                        raise ValueError(f"RSS больше {RSS_LIMIT} байт")
                    return local, self._parse(payload)
            except Exception as error:
                self.log.warning("RSS %s не прочиталась: %s", url, error)
                return [], []

        items: list[dict] = []
        with ThreadPoolExecutor(max_workers=max(1, min(4, len(self.feeds)))) as pool:
            for local, parsed in pool.map(load, self.feeds):
                for item in parsed:
                    by_title = matches(item["title"].lower(), local) if local else True
                    by_summary = matches(item["summary"].lower(), local) if local else False
                    if local and not (by_title or by_summary):
                        continue
                    item["по_заголовку"] = bool(by_title)
                    items.append(item)
        items.sort(key=lambda item: (item.get("по_заголовку", False),
                                     item.get("timestamp", 0)), reverse=True)
        selected = []
        count = max(1, int(limit))
        now = datetime.now().timestamp()
        db = self._require_context().store.db
        for item in items:
            inserted = db.execute(
                "INSERT OR IGNORE INTO rss_seen(link,seen) VALUES (?,?)",
                (item["link"], now))
            if inserted.rowcount:
                selected.append(item)
                if len(selected) == count:
                    break
        db.commit()
        return selected

    @staticmethod
    def _parse(payload: bytes) -> list[dict]:
        root = ET.fromstring(payload)
        out = []
        nodes = root.findall(".//item")
        if not nodes:
            nodes = [node for node in root.iter() if node.tag.rsplit("}", 1)[-1] == "entry"]
        for node in nodes:
            values = {}
            link = ""
            for child in node:
                key = child.tag.rsplit("}", 1)[-1]
                values[key] = "".join(child.itertext()).strip()
                if key == "link" and child.get("rel", "alternate") == "alternate" and not link:
                    link = child.attrib.get("href") or values[key]
            title = values.get("title", "")
            link = link or values.get("guid", "")
            if not title or not link:
                continue
            date = values.get("pubDate") or values.get("published") or values.get("updated") or ""
            try:
                stamp = email.utils.parsedate_to_datetime(date).timestamp()
            except (TypeError, ValueError, OverflowError):
                try:
                    stamp = datetime.fromisoformat(date.replace("Z", "+00:00")).timestamp()
                except ValueError:
                    stamp = 0
            out.append({"title": title, "link": link, "date": date,
                        "timestamp": stamp,
                        "summary": values.get("description") or values.get("summary", "")})
        return out

    @tool("Read configured RSS feeds with an optional keyword filter and item limit.")
    def rss_news(self, keywords: str = "", limit: int = 10) -> str:
        wanted = [word.strip() for word in keywords.split(",") if word.strip()] or None
        items = self.fetch(limit=min(20, limit), keywords=wanted)
        if not items:
            return "в RSS новых подходящих записей нет"
        return "\n".join(f"· {item['title']} — {item['date'] or 'дата не указана'}\n  {item['link']}"
                         for item in items)
