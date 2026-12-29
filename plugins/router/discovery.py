"""Resolve explicit search terms within this session's access rights."""

from ely.core.autonomy import filter_session_tools
from ely.core.safety import GUEST_TOOLS, MODERATOR_TOOLS
from ely.core.scope import current_role, current_scope, current_session
from ely.kernel import Plugin, tool


class Router(Plugin):
    def setup(self, ctx):
        self.app = None
        self.bus = ctx.bus

    @tool(
        "List installed modules with an empty query. Search a module or tool name to activate matching tools for this conversation.",
        core=True,
    )
    def tool_search(self, query: str = "", limit: int = 8) -> str:
        entry = self.app.registry.plugins.get("toolbox")
        if entry and entry.status == "loaded":
            return entry.instance.tool_search(query, limit)
        event = self.bus.emit(
            "tools.hidden", names=[], session=current_session(), scope=current_scope()
        )
        hidden = set(event.get("names") or []) | set(event.get("имена") or [])
        tools = self.app.registry.tools
        permitted = {"guest": GUEST_TOOLS, "moderator": MODERATOR_TOOLS}.get(
            current_role(), set(tools)
        )
        permitted = filter_session_tools(current_session(), permitted)
        choices = [
            t for t in tools.values() if t.name in permitted and t.name not in hidden
        ]
        query = query.casefold().strip()
        if not query:
            return ", ".join(sorted({t.owner for t in choices}))
        matches = sorted(
            [
                t
                for t in choices
                if query in (t.owner + " " + t.name + " " + t.description).casefold()
            ],
            key=lambda t: (query != t.name, t.name),
        )[: max(1, min(int(limit), 8))]
        if matches and current_session():
            self.bus.emit(
                "tools.activate",
                session=current_session(),
                scope=current_scope(),
                names=[m.name for m in matches],
            )
        return "\n".join(m.name + " · " + m.description[:180] for m in matches) or "[]"
