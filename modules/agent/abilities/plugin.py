"""Describe the capabilities available to Eliza."""

from __future__ import annotations

import json
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from ely.core.scope import current_scope, current_session
from ely.core.store import is_game_session
from ely.i18n import pack
from ely.kernel import Context, Manifest, Plugin, hook, tool
from ely.paths import profile_home

AREAS: list[tuple[str, list[str]]] = [
    ("Память и отношения", ["memory", "habits", "traits", "tom", "affect", "skills"]),
    ("Знания и интернет", ["research", "web", "rss", "briefing"]),
    ("Код и проекты", ["fs", "shell", "git", "verify", "codemap", "pulse", "sandbox", "sims", "goals"]),
    ("Компьютер хозяина", ["desktop"]),
    ("Творческие студии", ["studios", "design", "music", "video", "imagegen", "comfyui"]),
    ("Голос и тело", ["tts", "stt", "voice", "will"]),
    ("Чат и время", ["telegram", "daily", "scheduler"]),
    ("Самонаблюдение", ["logwatch", "trace", "engine", "router", "models", "governor", "watchdog"]),
    ("Внешние серверы", ["mcp", "toolbox", "abilities"]),
    ("Игра", ["gm"]),
]
OTHER = "Прочее"

FOLDED = {"Игра"}

SELF: dict[str, str] = {
    "will": ("свободное время — читаешь, ставишь опыты в Лаборатории, можешь заговорить первой; "
             "поздно вечером пишешь дневник, а «завтра хочу» из него становится твоими намерениями "
             "(заметки себе — my_notes)"),
    "pulse": "Пульс — видишь, что хозяин сейчас меняет в коде, и сама пишешь догадку зачем",
    "memory": "разговоры сами разбираются в эпизоды и факты; из них растёт Сад памяти",
    "affect": "настроение живёт само и видно в панели",
    "tts": "голос — твой клон; хозяин слышит ответы, say_aloud шлёт голосовое — "
            "настроение выбираешь сама: mood и метки [радостно], [шёпотом], [грустно]…",
    "stt": "голосовые и кружки слышишь как текст",
    "local_web": "панель хозяина на локальном порту и твоё 3D-тело в ней (avatar_act)",
    "telegram": "Telegram: хозяин, гости, игровые чаты",
    "watchdog": "сама следишь за дисками, памятью и GPU",
}

NEW_DAYS = 7

COMMITS = 8

TTL = 300.0

_SECTIONS = re.compile(r"const SECTIONS=\{(.*?)\};", re.S)
_SECTION = re.compile(r'(\w+):\["([^"]+)",\[([^\]]*)\]\]')
_SUBNAMES = re.compile(r"const SUBNAMES=\{(.*?)\};", re.S)
_PAIR = re.compile(r'(\w+):"([^"]+)"')

def first_sentence(text: str, limit: int = 150) -> str:
    """Take the first sentence, before the instructions for calling the tool."""
    one = " ".join(str(text or "").split())
    cut = re.split(r"(?<=[.!?])\s", one, maxsplit=1)[0]
    return cut if len(cut) <= limit else cut[:limit - 1].rstrip() + "…"

def tools_word(n: int) -> str:
    """Choose the Russian noun form for the number of tools."""
    tail = "инструмент" if n % 10 == 1 and n % 100 != 11 else (
        "инструмента" if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else "инструментов")
    return f"{n} {tail}"

def area_of(plugin: str) -> str:
    for title, names in AREAS:
        if plugin in names:
            return title
    return OTHER

def panel_sections(js: str) -> list[tuple[str, list[str]]]:

    block = _SECTIONS.search(js)
    if not block:
        return []
    names = dict(_PAIR.findall((_SUBNAMES.search(js) or [None, ""])[1] or ""))
    out = []
    for _, title, raw in _SECTION.findall(block.group(1)):
        subs = [names.get(v, "") for v in re.findall(r'"(\w+)"', raw)]
        out.append((title, [s for s in subs if s and s != title]))
    return out

_RAIL = re.compile(r'const SECTIONS: \[\(&str, &str, i32\); \d+\] = \[(.*?)\];', re.S)
_RAIL_ROW = re.compile(r'\(\s*"([^"]+)",\s*"[^"]*",\s*(\d+)\s*,?\s*\)')
_PAGE = re.compile(r'index:\s*(\d+);')
_TABS = re.compile(r'tabs:\s*\[([^\]]*)\]')
_TILE = re.compile(r'\{\s*title:\s*(?:UiLang\.t\()?"([^"]+)"')

WORKSTATION_NAVIGATION = (
    ("home", ()),
    ("chat", ()),
    ("game", ("gm", "library", "Steam", "recommend", "journal", "proton")),
    ("studio", ("images", "music", "compose", "voice", "video", "design", "code", "web", "lab")),
    ("memory", ("garden", "diary", "facts", "habits", "traits", "goals", "tasks", "work_tab")),
    ("system", ("feed", "models", "diagnostics", "trace", "skills", "journal", "settings", "plugins")),
)


def installed_sections(labels: dict) -> list[tuple[str, list[str]]]:
    return [(labels[title], [labels.get(key, key) for key in items])
            for title, items in WORKSTATION_NAVIGATION]


def desktop_sections(main_rs: str, app_slint: str, labels: dict | None = None) -> list[tuple[str, list[str]]]:

    if labels is None:
        labels = pack("ru")["workstation"]
    block = _RAIL.search(main_rs)
    if not block:
        return []
    tabs: dict[int, list[str]] = {}
    for chunk in app_slint.split("Page {")[1:]:
        page, got = _PAGE.search(chunk), _TABS.search(chunk)
        if not page or int(page.group(1)) in tabs:
            continue
        if got:
            tabs[int(page.group(1))] = re.findall(r'"([^"]+)"', got.group(1))
        elif tiles := _TILE.findall(chunk):

            tabs[int(page.group(1))] = tiles
    return [(labels.get(title, title), [labels.get(t, t) for t in tabs.get(int(page), []) if t != title])
            for title, page in _RAIL_ROW.findall(block.group(1))]

class AbilitiesPlugin(Plugin):
    manifest = Manifest(name="abilities", version="0.1.0",
                        provides=["hook:prompt.build", "tool:my_abilities"])

    def setup(self, ctx: Context) -> None:
        self.ctx, self.log = ctx, ctx.log
        self.app: Any = None
        raw = getattr(ctx.cfg, "abilities", None) or {}
        self.enabled = bool(raw.get("enabled", True))
        self.repo = Path(str(raw.get("repo", str(profile_home() / "workspace")))).expanduser()
        self.path = Path(ctx.cfg.paths.home) / "abilities.json"
        self._lock = threading.Lock()
        self._cache: tuple[float, str, str] = (0.0, "", "")

    def health(self) -> tuple[bool, str]:
        tools = self._tools()
        return True, f"знаю {len(tools)} инструментов в {len(self._by_area(tools))} областях"

    def _tools(self) -> dict[str, Any]:
        reg = getattr(self.app, "registry", None)
        return dict(getattr(reg, "tools", {}) or {})

    def _plugins(self) -> dict[str, Any]:
        reg = getattr(self.app, "registry", None)
        return dict(getattr(reg, "plugins", {}) or {})

    def _by_area(self, tools: dict[str, Any]) -> dict[str, dict[str, list[str]]]:
        """Group tool names by area and plugin in AREAS order."""
        out: dict[str, dict[str, list[str]]] = {t: {} for t, _ in AREAS}
        for name, spec in sorted(tools.items()):
            owner = str(getattr(spec, "owner", "") or "?")
            out.setdefault(area_of(owner), {}).setdefault(owner, []).append(name)
        return {k: v for k, v in out.items() if v}

    def _hidden(self) -> set[str]:
        bus = getattr(self.ctx, "bus", None)
        if bus is None:
            return set()
        try:
            ev = bus.emit("tools.hidden", names=[], hook_timeout=1.0)
            return set(ev.get("names") or []) | set(ev.get("имена") or [])
        except Exception as error:                       # noqa: BLE001
            self.log.warning("скрытые не собрались: %s", error)
            return set()

    def _seen(self, names: list[str]) -> dict[str, float]:

        with self._lock:
            try:
                seen = json.loads(self.path.read_text(encoding="utf-8")).get("seen") or {}
                first = False
            except (OSError, ValueError):
                seen, first = {}, True
            now = time.time()
            added = [n for n in names if n not in seen]
            for n in added:
                seen[n] = 0.0 if first else now
            if added:
                try:
                    self.path.write_text(json.dumps({"seen": seen}, ensure_ascii=False, indent=1),
                                         encoding="utf-8")
                except OSError as error:
                    self.log.warning("abilities.json не записался: %s", error)
            return {k: float(v) for k, v in seen.items()}

    def _commits(self) -> list[str]:
        if not (self.repo / ".git").exists():
            return []
        try:
            out = subprocess.run(
                ["git", "-C", str(self.repo), "log", f"-{COMMITS}", f"--since={NEW_DAYS}.days",
                 "--format=%ct\t%s"], capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError) as error:
            self.log.warning("git log не прочитался: %s", error)
            return []
        lines = []
        for row in out.splitlines():
            at, _, subject = row.partition("\t")
            if subject.strip():
                day = time.strftime("%d.%m", time.localtime(int(at or 0)))
                lines.append(f"{day} {first_sentence(subject, 120)}")
        return lines

    def _panel(self) -> list[tuple[str, list[str]]]:

        entry = self._plugins().get("local_web")
        from ely.workstation import executable_name

        cfg = getattr(getattr(self, "ctx", None), "cfg", None)
        labels = pack(getattr(cfg, "locale", "ru"))["workstation"]
        if cfg and (cfg.paths.home / "bin" / executable_name()).is_file():
            return installed_sections(labels)
        root = getattr(getattr(entry, "manifest", None), "path", None)
        for base in ([Path(root).parents[1]] if root else []) + [self.repo]:
            app = base / "desktop" / "app"
            try:
                got = desktop_sections((app / "src" / "main.rs").read_text(encoding="utf-8"),
                                       (app / "ui" / "app.slint").read_text(encoding="utf-8"), labels)
            except OSError:
                continue
            if got:
                return got
        if root is None:
            return []
        try:
            return panel_sections((Path(root) / "static" / "sumerki.js").read_text(encoding="utf-8"))
        except OSError:
            return []

    def catalog(self) -> str:
        tools = self._tools()
        key = ",".join(sorted(tools))
        at, was, text = self._cache
        if was == key and time.monotonic() - at < TTL:
            return text
        text = self._build(tools)
        self._cache = (time.monotonic(), key, text)
        return text

    def _build(self, tools: dict[str, Any]) -> str:
        panel = self._panel()
        views = [f"view:{s}" for _, subs in panel for s in subs]
        seen = self._seen(sorted(tools) + views)
        fresh = time.time() - NEW_DAYS * 86400
        new = [n for n in sorted(tools) if seen.get(n, 0) > fresh]
        new += [v[5:] for v in views if seen.get(v, 0) > fresh]
        plugins = self._plugins()
        lines = [f"## Что у тебя есть ({tools_word(len(tools))}, сверено с реестром)",
                 "Всё это твоё и работает. Базовые уже подключены; любой другой — tool_search по "
                 "имени, и он подключится сразу. my_abilities(область) расскажет об области подробно "
                 "и подключит её целиком. Не говори «не умею», не заглянув сюда."]
        for title, owners in self._by_area(tools).items():
            names = [n for o in owners.values() for n in o if not getattr(tools[n], "core", False)]
            if title in FOLDED:
                lines.append(f"- {title}: {tools_word(sum(len(o) for o in owners.values()))} ведущей "
                             "— подключаются за игровым столом сами.")
            elif names:
                lines.append(f"- {title}: {', '.join(names)}")
        selfish = [line for name, line in SELF.items() if name in plugins]
        if selfish:
            lines.append("Само, без вызова: " + "; ".join(selfish) + ".")
        if panel:
            lines.append("Панель хозяина: " + " · ".join(
                f"{t}" + (f" ({', '.join(s)})" if s else "") for t, s in panel) + ".")
        if new:
            lines.append("Новое у тебя за неделю: " + ", ".join(new) + ".")
        commits = self._commits()
        if commits:
            lines.append("Что в тебе менялось (коммиты хозяина, свежие сверху):")
            lines += [f"  {c}" for c in commits]
        return "\n".join(lines)

    @hook("prompt.build", priority=45)
    def tell_abilities(self, ev) -> None:

        if not self.enabled:
            return
        if str(ev.get("role") or "admin") != "admin" or is_game_session(str(ev.get("session") or "")):
            return
        try:
            text = self.catalog()
        except Exception as error:                       # noqa: BLE001
            self.log.warning("каталог не собрался: %s", error)
            return
        chunks = ev.get("chunks")
        if text and isinstance(chunks, list):
            chunks.append(text)

    @tool("List actual installed capabilities, optionally for one area. Check availability before "
          "offering work.")
    def my_abilities(self, area: str = "") -> str:
        tools = self._tools()
        grouped = self._by_area(tools)
        want = " ".join(str(area or "").lower().split())
        if not want:
            return "\n".join([f"{t}: {tools_word(sum(len(o) for o in owners.values()))} "
                              f"({', '.join(owners)})" for t, owners in grouped.items()]
                             + ["", "Спроси область: my_abilities(«код»)."])
        hit = self._match(want, grouped, tools)
        if not hit:
            return (f"области «{area}» нет. Есть: {', '.join(grouped)}. "
                    "Можно и по имени плагина или инструмента.")
        title, owners = hit
        plugins = self._plugins()
        hidden = self._hidden()
        lines = [f"## {title}"]
        for owner, names in owners.items():
            m = getattr(plugins.get(owner), "manifest", None)
            lines.append(f"\n{owner} — {getattr(m, 'description', '') or 'без описания'}")
            if owner in SELF:
                lines.append(f"   само: {SELF[owner]}")
            for n in names:
                spec = tools[n]
                mark = " (базовый)" if getattr(spec, "core", False) else (
                    " (сейчас скрыт)" if n in hidden else "")
                lines.append(f" • {n}{mark} — {first_sentence(spec.description)}")
                req = (getattr(spec, "params", None) or {}).get("required") or []
                if req:
                    lines.append(f"     обязательные: {', '.join(map(str, req))}")
        wake = [n for ns in owners.values() for n in ns
                if not getattr(tools[n], "core", False) and n not in hidden]
        bus = getattr(self.ctx, "bus", None)
        if wake and title not in FOLDED and bus is not None:
            bus.emit("tools.activate", names=wake, scope=current_scope(), session=current_session())
            lines.append(f"\nПодключено на эту сессию: {len(wake)}. Зови как обычно.")
        return "\n".join(lines)

    @staticmethod
    def _match(want: str, grouped: dict[str, dict[str, list[str]]],
               tools: dict[str, Any]) -> tuple[str, dict[str, list[str]]] | None:
        """Match an area by keyword, plugin or tool name."""
        for title, owners in grouped.items():
            if want in title.lower() or any(w[:5] in title.lower() for w in want.split() if len(w) > 3):
                return title, owners
        for title, owners in grouped.items():
            if want in owners:
                return title, {want: owners[want]}
        spec = tools.get(want)
        if spec is not None:
            owner = str(getattr(spec, "owner", "") or "?")
            title = area_of(owner)
            return title, {owner: grouped.get(title, {}).get(owner, [want])}
        return None
