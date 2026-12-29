"""Find available tools."""

from __future__ import annotations

import re
import struct
import time

from ely.core.autonomy import filter_session_tools
from ely.core.safety import GUEST_TOOLS, MODERATOR_TOOLS
from ely.core.scope import current_role, current_scope, current_session
from ely.kernel import Context, Manifest, Plugin, tool

MCP_TTL = 60.0

PER_GROUP = 8

# English schemas alone cannot distinguish a page reader from a publisher
# when the model describes its task in the language of the conversation.
_WEB_ACTIONS = {
    "web_fetch": (
        re.compile(r"\b(?:read|fetch|open|load|download)\b|\b(?:загруз|откр|прочит|чита|получ|скач)\w*|读取|打开|抓取|取得|開く|読む|読み込"),
        re.compile(r"\b(?:url|link|webpage|page|website)\b|\b(?:страниц|ссылк|сайт)\w*|网页|链接|ページ|リンク"),
    ),
    "web_search": (
        re.compile(r"\b(?:search|find|look up)\b|\b(?:най|поиск|искать|ищи)\w*|搜索|查找|検索|探す"),
        re.compile(r"\b(?:web|online|internet)\b|\b(?:интернет|сети|веб)\w*|网上|网络|ウェブ|ネット"),
    ),
}


class ToolboxPlugin(Plugin):
    manifest = Manifest(name="toolbox", version="0.2.0", provides=["tool:tool_search"])

    def setup(self, ctx: Context) -> None:
        self.ctx = ctx
        self.app = None

        self._mcp_asked: dict[str, float] = {}

    @tool(
        "Find available tools by task or name. Use the returned identifiers and parameter "
        "schemas.",
        core=True,
    )
    def tool_search(self, query: str, limit: int = 5) -> str:
        if self.app is None:
            return "реестр недоступен"
        query = query.strip()[:512]
        role = current_role()
        if query and role == "admin" and not current_session().startswith("will-"):
            self._mcp_discover(query)
        event = self._require_context().bus.emit(
            "tools.hidden",
            names=[],
            session=current_session(),
            scope=current_scope(),
            hook_timeout=1.0,
        )
        hidden = set(event.get("names") or []) | set(event.get("имена") or [])
        tools = self.app.registry.tools.copy()
        permitted = {"guest": GUEST_TOOLS, "moderator": MODERATOR_TOOLS}.get(
            role, tools
        )
        permitted = filter_session_tools(current_session(), permitted)
        choices = {
            name: spec
            for name, spec in tools.items()
            if name in permitted and name not in hidden
        }
        if not query:
            return ", ".join(sorted({s.owner for s in choices.values()}))
        words = [w for w in re.split(r"\W+", query.casefold()) if len(w) >= 2]
        scores = {
            name: self._score(query, words, name, spec)
            for name, spec in choices.items()
        }
        if role == "admin" and not any(scores.values()):
            scores.update(self._semantic(query, choices))
        matches = sorted(
            (name for name, score in scores.items() if score > 0),
            key=lambda name: (-scores[name], name),
        )[: max(1, min(int(limit), 8))]
        if not matches:
            return self._nothing_found(choices)
        self._activate(matches)
        lines = []
        for name in matches:
            spec = choices[name]
            lines.append(f"{name} · {spec.description[:180]}")
            if required := self._required(spec):
                lines.append("   (" + ", ".join(required) + ")")
        return "\n".join(lines)

    def _score(self, query: str, words: list[str], name: str, spec) -> float:
        from ely.core.morph import overlap

        term = query.casefold()
        if term == name.casefold():
            return 1000.0
        if term == spec.owner.casefold():
            return 900.0
        if name in _WEB_ACTIONS and all(part.search(term) for part in _WEB_ACTIONS[name]):
            return 100.0
        text = f"{spec.owner} {name} {spec.description}".casefold()
        return (
            8.0 * (term in text)
            + sum(w in text for w in words)
            + 4.0 * overlap(query, text)
        )

    def _semantic(self, query, choices):
        entry = self.app.registry.plugins.get("memory")
        emb = getattr(getattr(entry, "instance", None), "embedder", None)
        if not choices or not emb or entry.status != "loaded":
            return {}
        try:
            if not emb.alive():
                return {}
            texts = [
                f"{name} {spec.description[:180]}" for name, spec in choices.items()
            ]
            blobs = emb.embed([query, *texts], timeout=3)
            if len(blobs) != len(texts) + 1:
                return {}
            unpack = struct.Struct(f"<{len(blobs[0]) // 4}f").unpack
            needle = unpack(blobs[0])
            return {
                name: sum(a * b for a, b in zip(needle, unpack(blob), strict=True))
                for name, blob in zip(choices, blobs[1:], strict=True)
            }
        except Exception as error:
            self._require_context().log.debug("tool search: %s", error)
            return {}

    def _mcp_discover(self, query: str) -> None:
        """Query external servers at most once per minute for each search."""
        asked = self._mcp_asked.get(query)
        if asked is not None and time.monotonic() - asked < MCP_TTL:
            return
        if self.app is None:
            return
        entry = self.app.registry.plugins.get("mcp")
        instance = getattr(entry, "instance", None) if entry else None
        if instance is None or entry.status != "loaded":
            return
        try:
            instance.discover(query)
        except Exception as error:  # noqa: BLE001
            self._require_context().log.warning("ленивый поиск MCP не удался: %s", error)
            return
        if len(self._mcp_asked) >= 128:
            self._mcp_asked.pop(next(iter(self._mcp_asked)), None)
        self._mcp_asked[query] = time.monotonic()

    def _nothing_found(self, choices) -> str:
        if current_role() != "admin":
            return "[]"
        available = sorted(n for n, s in choices.items() if not s.core)
        groups: dict[str, list[str]] = {}
        for name in available:
            groups.setdefault(name.split("_", 1)[0], []).append(name)
        lines = []
        for prefix, names in sorted(groups.items()):
            shown = ", ".join(names[:PER_GROUP])
            tail = f" …+{len(names) - PER_GROUP}" if len(names) > PER_GROUP else ""
            lines.append(f"  {prefix}: {shown}{tail}")
        return "\n".join(lines) or "[]"

    @staticmethod
    def _required(spec) -> list[str]:
        """Read required parameter names from the tool's JSON schema."""
        params = getattr(spec, "params", None) or {}
        value = params.get("required") if isinstance(params, dict) else None
        return [str(x) for x in value] if isinstance(value, (list, tuple)) else []

    def _activate(self, names: list[str]) -> None:

        if session := current_session():
            self._require_context().bus.emit(
                "tools.activate", names=names, scope=current_scope(), session=session
            )
