"""Access Telegraph and convert Markdown into supported Node trees."""
from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path

API = "https://api.telegra.ph"
_BLOCK = re.compile(r"```([^\n`]*)\n(.*?)```", re.S)
_LINK = re.compile(r"\[([^]]+)]\((https?://[^)]+)\)")
_IMAGE = re.compile(r"!\[([^]]*)]\((https?://[^)]+)\)")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)*\|?\s*$")

class TelegraphError(RuntimeError):
    pass

def _inline(text: str) -> list:
    """Build safe inline nodes without executing arbitrary HTML."""
    nodes: list = []
    cursor = 0
    token = re.compile(
        r"!\[([^]]*)]\((https?://[^)]+)\)|\[([^]]+)]\((https?://[^)]+)\)|"
        r"`([^`\n]+)`|\*\*(.+?)\*\*|\*([^*\n]+)\*|~~(.+?)~~")
    for match in token.finditer(text):
        if match.start() > cursor:
            nodes.append(text[cursor:match.start()])
        if match.group(2):
            nodes.append({"tag": "img", "attrs": {"src": match.group(2)}})
        elif match.group(4):
            nodes.append({"tag": "a", "attrs": {"href": match.group(4)},
                          "children": [match.group(3)]})
        elif match.group(5):
            nodes.append({"tag": "code", "children": [match.group(5)]})
        elif match.group(6):
            nodes.append({"tag": "strong", "children": [match.group(6)]})
        elif match.group(8):
            nodes.append({"tag": "s", "children": [match.group(8)]})
        else:
            nodes.append({"tag": "em", "children": [match.group(7)]})
        cursor = match.end()
    if cursor < len(text):
        nodes.append(text[cursor:])
    return nodes or [""]

def markdown_to_nodes(markdown: str) -> list[dict]:
    """Preserve article structure and exclude raw HTML from Telegraph."""
    lines = str(markdown or "").splitlines()
    nodes: list[dict] = []
    cursor = 0
    while cursor < len(lines):
        line = lines[cursor]
        if line.startswith("```"):
            language = line[3:].strip()
            body: list[str] = []
            cursor += 1
            while cursor < len(lines) and not lines[cursor].startswith("```"):
                body.append(lines[cursor]); cursor += 1
            attrs = {"class": f"language-{language}"} if language else {}
            code = {"tag": "code", "children": ["\n".join(body)]}
            nodes.append({"tag": "pre", "attrs": attrs, "children": [code]})
        elif (cursor + 1 < len(lines) and "|" in line
              and _TABLE_SEP.match(lines[cursor + 1])):

            from .format import _table_as_text
            table = [line]
            cursor += 2
            while cursor < len(lines) and "|" in lines[cursor] and lines[cursor].strip():
                table.append(lines[cursor]); cursor += 1
            nodes.append({"tag": "pre", "children": [
                {"tag": "code", "children": ["\n".join(_table_as_text(table))]}]})
            continue
        elif re.match(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$", line):
            nodes.append({"tag": "hr"})
        elif match := re.match(r"^(#{1,6})\s+(.+)$", line):
            tag = "h3" if len(match.group(1)) >= 3 else "h4"
            nodes.append({"tag": tag, "children": _inline(match.group(2))})
        elif re.match(r"^\s*>\s?", line):
            quote: list[str] = []
            while cursor < len(lines) and re.match(r"^\s*>\s?", lines[cursor]):
                quote.append(re.sub(r"^\s*>\s?", "", lines[cursor])); cursor += 1
            nodes.append({"tag": "blockquote", "children": _inline("\n".join(quote))})
            continue
        elif re.match(r"^\s*(?:[-*+] |\d+[.)] )", line):
            ordered = bool(re.match(r"^\s*\d+[.)] ", line))
            items: list[dict] = []
            while cursor < len(lines):
                item = re.match(r"^\s*(?:[-*+] |\d+[.)] )(.*)$", lines[cursor])
                if not item:
                    break
                items.append({"tag": "li", "children": _inline(item.group(1))})
                cursor += 1
            nodes.append({"tag": "ol" if ordered else "ul", "children": items})
            continue
        elif line.strip():
            paragraph = [line.strip()]
            cursor += 1
            while (cursor < len(lines) and lines[cursor].strip()
                   and not re.match(r"^(?:#{1,6}\s|```|\s*>|\s*(?:[-*+] |\d+[.)] ))",
                                    lines[cursor])
                   and not (cursor + 1 < len(lines) and "|" in lines[cursor]
                            and _TABLE_SEP.match(lines[cursor + 1]))):
                paragraph.append(lines[cursor].strip()); cursor += 1
            image = _IMAGE.fullmatch(" ".join(paragraph))
            if image:
                nodes.append({"tag": "figure", "children": [
                    {"tag": "img", "attrs": {"src": image.group(2)}},
                    {"tag": "figcaption", "children": [image.group(1)]}]})
            else:
                nodes.append({"tag": "p", "children": _inline(" ".join(paragraph))})
            continue
        cursor += 1
    return nodes

class Telegraph:
    def __init__(self, token_file: Path, opener: Callable | None = None) -> None:
        self.token_file = token_file
        self.opener = opener or urllib.request.urlopen

    def _call(self, method: str, **params) -> dict:
        data = urllib.parse.urlencode({
            key: json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list))
            else value for key, value in params.items() if value not in (None, "")
        }).encode()
        request = urllib.request.Request(f"{API}/{method}", data=data, method="POST")
        try:
            with self.opener(request, timeout=30) as response:
                payload = json.loads(response.read().decode("utf-8", "replace"))
        except Exception as error:
            raise TelegraphError(f"{method}: {error}") from error
        if not payload.get("ok"):
            raise TelegraphError(f"{method}: {payload.get('error', 'неизвестная ошибка')}")
        return payload["result"]

    def token(self) -> str:
        if self.token_file.exists():
            return self.token_file.read_text(encoding="utf-8").strip()
        account = self._call("createAccount", short_name="Eliza",
                             author_name="Элиза")
        token = str(account.get("access_token") or "")
        if not token:
            raise TelegraphError("createAccount не вернул access_token")
        self.token_file.parent.mkdir(parents=True, exist_ok=True)
        temp = self.token_file.with_suffix(".tmp")
        temp.write_text(token, encoding="utf-8")
        temp.chmod(0o600)
        temp.replace(self.token_file)
        return token

    def publish(self, title: str, body: str, author_name: str = "Элиза") -> str:
        result = self._call("createPage", access_token=self.token(),
                            title=title.strip()[:256], author_name=author_name,
                            content=markdown_to_nodes(body), return_content=False)
        url = str(result.get("url") or "")
        if not url:
            raise TelegraphError("createPage не вернул URL")
        return url

    def edit(self, url: str, title: str, body: str,
             author_name: str = "Элиза") -> str:

        path = str(url or "").rstrip("/").rsplit("/", 1)[-1]
        if not path:
            raise TelegraphError("edit: из ссылки не вынимается path")
        result = self._call("editPage", access_token=self.token(), path=path,
                            title=title.strip()[:256], author_name=author_name,
                            content=markdown_to_nodes(body),
                            return_content=False)
        return str(result.get("url") or url)
