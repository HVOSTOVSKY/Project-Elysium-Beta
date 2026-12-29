"""Extract page contents without external dependencies."""

from __future__ import annotations

import html
import json
import logging
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

from ely.core import quiet

_log = logging.getLogger("ely.web.extract")

VOID_TAGS = {"br", "img", "hr", "input", "meta", "link", "source", "wbr",
             "area", "base", "col", "embed", "param", "track"}

DROP_TAGS = {"script", "style", "noscript", "svg", "canvas", "iframe",
             "nav", "header", "footer", "aside", "form", "button", "select"}
BLOCK_TAGS = {"p", "li", "pre", "blockquote", "h1", "h2", "h3", "h4",
              "td", "dd", "figcaption"}
CONTAINER_TAGS = {"article", "main", "section", "div", "body"}
JUNK_HINT = re.compile(
    r"(comment|sidebar|advert|banner|promo|cookie|subscribe|newsletter|"
    r"related|share|social|breadcrumb|pagination|menu|widget|popup)", re.I)

@dataclass
class Page:
    url: str = ""
    title: str = ""
    text: str = ""
    author: str = ""
    published: str = ""
    lang: str = ""
    description: str = ""
    links: int = 0
    words: int = 0
    meta: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.words >= 60

class _Extractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[dict] = []
        self.containers: list[dict] = []
        self.drop_depth = 0
        self.junk_nest = 0
        self.current_block: list[str] | None = None
        self.block_tag = ""
        self.title = ""
        self.in_title = False
        self.meta: dict[str, str] = {}
        self.lang = ""
        self.links = 0
        self.jsonld: list[dict] = []
        self._in_jsonld = False
        self._jsonld_buf: list[str] = []

    def handle_starttag(self, tag: str, attrs_list: list) -> None:
        attrs = dict(attrs_list)
        if tag == "html" and not self.lang:
            self.lang = (attrs.get("lang") or "")[:5]
        if tag == "script" and attrs.get("type") == "application/ld+json":
            self._in_jsonld = True
            self._jsonld_buf = []
            return
        if self.drop_depth and tag not in VOID_TAGS:

            self.junk_nest += 1
            return
        if tag in DROP_TAGS:
            self.drop_depth += 1
            return
        if self.drop_depth:
            return
        klass = f"{attrs.get('class', '')} {attrs.get('id', '')}"
        if JUNK_HINT.search(klass):

            self.drop_depth += 1
            self.junk_nest = 0
            return
        if tag == "meta":
            self._meta(attrs)
            return
        if tag == "title":
            self.in_title = True
            return
        if tag == "a":
            self.links += 1
        if tag == "br":
            if self.current_block is not None:
                self.current_block.append("\n")
            return
        if tag in CONTAINER_TAGS:
            node = {"tag": tag, "chars": 0, "parts": [], "junk": False}
            self.stack.append(node)
            self.containers.append(node)
            return
        if tag in BLOCK_TAGS:
            self.current_block = []
            self.block_tag = tag

    def handle_endtag(self, tag: str) -> None:
        if self._in_jsonld and tag == "script":
            self._in_jsonld = False
            try:
                data = json.loads("".join(self._jsonld_buf))
                self.jsonld.extend(data if isinstance(data, list) else [data])
            except Exception as fault:                            # noqa: S110, BLE001
                quiet.warn(_log, "extract.handle_endtag: %s", fault)

                pass
            return
        if tag in DROP_TAGS and self.drop_depth:
            self.drop_depth -= 1
            return
        if self.drop_depth:
            if self.junk_nest > 0:
                self.junk_nest -= 1
            else:
                self.drop_depth = max(0, self.drop_depth - 1)
            return
        if tag == "title":
            self.in_title = False
            return
        if tag in CONTAINER_TAGS and self.stack:
            self.stack.pop()
            return
        if tag in BLOCK_TAGS and self.current_block is not None:
            text = " ".join("".join(self.current_block).split())
            if text:
                prefix = "\n" if self.block_tag.startswith("h") else ""
                bullet = "• " if self.block_tag == "li" else ""
                payload = f"{prefix}{bullet}{text}"
                for node in self.stack:
                    node["chars"] += len(text)
                    node["parts"].append(payload)
            self.current_block = None

    def handle_data(self, data: str) -> None:
        if self._in_jsonld:
            self._jsonld_buf.append(data)
            return
        if self.drop_depth:
            return
        if self.in_title:
            self.title += data
            return
        if self.current_block is not None:
            self.current_block.append(data)

    def _meta(self, attrs: dict) -> None:
        key = (attrs.get("property") or attrs.get("name") or "").lower()
        value = attrs.get("content") or ""
        if key and value:
            self.meta[key] = value

def extract(raw_html: str, url: str = "") -> Page:
    try:
        import trafilatura
        text = trafilatura.extract(raw_html, include_comments=False,
                                   include_tables=True, url=url or None)
    except ModuleNotFoundError as fault:

        if fault.name != "trafilatura":
            quiet.warn(_log, "extract.extract: %s", fault)
        text = None
    except Exception as fault:
        quiet.warn(_log, "extract.extract: %s", fault)
        text = None

    parser = _Extractor()
    try:
        parser.feed(raw_html)
    except Exception as fault:                                    # noqa: S110, BLE001
        quiet.warn(_log, "extract.extract: %s", fault)

        pass

    if not text:
        best = max(parser.containers, key=lambda n: n["chars"], default=None)
        text = "\n".join(best["parts"]) if best else ""
    text = re.sub(r"\n{3,}", "\n\n", html.unescape(text or "")).strip()

    meta = parser.meta
    return Page(
        url=url,
        title=(meta.get("og:title") or " ".join(parser.title.split())
               or meta.get("twitter:title") or "")[:300],
        text=text,
        description=(meta.get("description") or meta.get("og:description") or "")[:500],
        author=_author(meta, parser.jsonld),
        published=_published(meta, parser.jsonld),
        lang=parser.lang or meta.get("og:locale", "")[:5],
        links=parser.links,
        words=len(text.split()),
        meta=meta,
    )

def _author(meta: dict, jsonld: list[dict]) -> str:
    for key in ("author", "article:author", "og:article:author", "twitter:creator"):
        if value := meta.get(key):
            return value[:120]
    for block in jsonld:
        author = block.get("author")
        if isinstance(author, dict):
            return str(author.get("name", ""))[:120]
        if isinstance(author, list) and author:
            first = author[0]
            return str(first.get("name") if isinstance(first, dict) else first)[:120]
        if isinstance(author, str):
            return author[:120]
    return ""

DATE_RX = re.compile(r"(\d{4})-(\d{2})-(\d{2})")

def _published(meta: dict, jsonld: list[dict]) -> str:
    candidates = [meta.get(k) for k in (
        "article:published_time", "datepublished", "date", "og:updated_time",
        "article:modified_time", "pubdate")]
    candidates += [b.get("datePublished") or b.get("dateCreated") for b in jsonld]
    for value in candidates:
        if value and (m := DATE_RX.search(str(value))):
            return m.group(0)
    return ""
