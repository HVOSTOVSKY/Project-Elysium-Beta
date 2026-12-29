"""Run isolated MCP processes on demand using JSON-RPC over stdio."""
from __future__ import annotations

import hashlib
import json
import os
import queue
import re
import subprocess
import threading
from dataclasses import dataclass, field
from typing import Any

from ely.kernel import Context, Manifest, Plugin, Risk, ToolSpec

PROTOCOL_VERSION = "2025-06-18"
MAX_TOOL_PAGES = 100
MAX_SERVER_TOOLS = 512

@dataclass
class Server:
    name: str
    command: str
    args: list[str]
    env: dict[str, str]
    timeout: float
    risk: Risk
    description: str = ""
    process: subprocess.Popen | None = None
    reader: threading.Thread | None = None
    pending: dict[int, queue.Queue] = field(default_factory=dict)
    tools: dict[str, dict] = field(default_factory=dict)
    next_id: int = 1
    lock: threading.RLock = field(default_factory=threading.RLock)

class MCPPlugin(Plugin):
    manifest = Manifest(name="mcp", version="0.1.0", provides=["service:mcp"])

    def setup(self, ctx: Context) -> None:
        self.ctx, self.log, self.app = ctx, ctx.log, None
        raw = getattr(ctx.cfg, "mcp", None) or {}
        configured = raw.get("servers", {})
        self.servers: dict[str, Server] = {}
        self._catalog_lock = threading.Lock()
        self._registered: dict[tuple[str, str], ToolSpec] = {}
        for name, spec in configured.items() if isinstance(configured, dict) else []:
            if not isinstance(spec, dict) or not spec.get("enabled", True):
                continue
            command = str(spec.get("command") or "")
            if not command:
                self.log.warning("MCP %s пропущен: нет command", name)
                continue
            risk_name = str(spec.get("risk", "danger")).lower()
            risk = Risk(risk_name) if risk_name in {r.value for r in Risk} else Risk.DANGER
            self.servers[name] = Server(
                name=name, command=command,
                args=[str(value) for value in spec.get("args", [])],
                env={str(key): str(value) for key, value in spec.get("env", {}).items()},
                timeout=float(spec.get("timeout_sec", raw.get("timeout_sec", 30))),
                risk=risk, description=str(spec.get("description", "")))

    def health(self) -> tuple[bool, str]:
        running = sum(1 for server in self.servers.values()
                      if server.process is not None and server.process.poll() is None)
        return True, f"серверов {len(self.servers)}, запущено {running}"

    def probe(self, *, limit: int = 3, timeout: float = 8.0) -> list[dict]:

        out: list[dict] = []
        if not self.servers:
            return out
        alive = [s for s in self.servers.values()
                 if s.process is not None and s.process.poll() is None]
        cold = [s for s in self.servers.values() if s not in alive]
        order = (alive + cold)[:max(1, int(limit))]
        for server in order:
            row: dict[str, Any] = {"name": server.name, "ok": False,
                                   "tools": 0, "error": ""}
            old_timeout = server.timeout
            try:
                server.timeout = min(float(timeout), old_timeout or timeout)
                self._ensure(server)
                row["tools"] = len(server.tools)
                row["ok"] = True
            except Exception as error:  # noqa: BLE001
                row["error"] = f"{type(error).__name__}: {error}"
                self._stop(server)
            finally:
                server.timeout = old_timeout
            out.append(row)
        return out

    def teardown(self) -> None:
        for server in self.servers.values():
            self._stop(server)

    def discover(self, query: str = "") -> list[str]:
        """Initialize only during tool_search, never during plugin loading."""
        registered: list[str] = []
        low = query.lower()
        candidates = list(self.servers.values())
        described = [server for server in candidates
                     if server.name.lower() in low or
                     any(word in (server.description.lower()) for word in re.findall(r"\w{3,}", low))]

        for server in (described or candidates):
            with server.lock:
                try:
                    self._ensure(server)
                    registered.extend(self._register(server))
                except Exception as error:
                    self.log.warning("MCP %s недоступен: %s", server.name, error)
                    self._stop(server)
        return registered

    def _ensure(self, server: Server) -> None:
        if server.process is not None and server.process.poll() is None and server.tools:
            return
        self._stop(server)
        server.process = subprocess.Popen(
            [server.command, *server.args], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", bufsize=1,
            env={**os.environ, **server.env})
        server.reader = threading.Thread(target=self._read_loop, args=(server,),
                                         daemon=True, name=f"mcp-{server.name}")
        server.reader.start()
        self._request(server, "initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "elysium", "version": "0.3"},
        })
        self._notify(server, "notifications/initialized", {})
        cursor = None
        seen_cursors: set[str] = set()
        for _page_number in range(MAX_TOOL_PAGES):
            params: dict[str, Any] = ({"cursor": cursor} if cursor
                                      else {})
            page = self._request(server, "tools/list", params)
            items = page.get("tools", [])
            if not isinstance(items, list):
                raise RuntimeError(f"MCP {server.name}: tools должен быть списком")
            for item in items:
                if isinstance(item, dict) and item.get("name"):
                    server.tools[str(item["name"])] = item
                    if len(server.tools) >= MAX_SERVER_TOOLS:
                        if log := getattr(self, "log", None):
                            log.warning("MCP %s: каталог обрезан до %d инструментов",
                                        server.name, MAX_SERVER_TOOLS)
                        return
            next_cursor = page.get("nextCursor")
            if not next_cursor:
                return
            next_cursor = str(next_cursor)
            if next_cursor in seen_cursors:
                if log := getattr(self, "log", None):
                    log.warning("MCP %s: сервер повторил cursor, останавливаю каталог",
                                server.name)
                return
            seen_cursors.add(next_cursor)
            cursor = next_cursor
        if log := getattr(self, "log", None):
            log.warning("MCP %s: каталог остановлен после %d страниц",
                        server.name, MAX_TOOL_PAGES)

    def _register(self, server: Server) -> list[str]:
        if self.app is None:
            return []
        with self._catalog_lock:
            entry = self.app.registry.plugins.get("mcp")
            tools = self.app.registry.tools
            for key, spec in list(self._registered.items()):
                if key[0] != server.name or key[1] in server.tools:
                    continue
                if tools.get(spec.name) is spec:
                    tools.pop(spec.name)
                if entry and spec.name in entry.tools:
                    entry.tools.remove(spec.name)
                del self._registered[key]
            names = []
            for original, schema in server.tools.items():
                key = server.name, original
                prior = self._registered.get(key)
                if prior and tools.get(prior.name) is prior:
                    name = prior.name
                else:
                    name = self._available_name(tools, server.name, original)
                params = schema.get("inputSchema") or {
                    "type": "object", "properties": {}, "additionalProperties": True}
                description = f"MCP {server.name}: {schema.get('description') or original}"
                if (not prior or tools.get(name) is not prior or prior.params != params
                        or prior.description != description or prior.risk != server.risk):
                    spec = ToolSpec(
                        name=name, description=description, params=params,
                        fn=self._callable(server.name, original),
                        risk=server.risk, owner="mcp", core=False,
                        side_effects=server.risk is not Risk.SAFE)
                    self._registered[key] = tools[name] = spec
                    if entry is not None and name not in entry.tools:
                        entry.tools.append(name)
                names.append(name)
            return names

    @staticmethod
    def _available_name(tools, server, original):
        prefix = re.sub(r"\W+", "_", server).strip("_")
        local = re.sub(r"\W+", "_", original).strip("_")
        base = f"mcp_{prefix}_{local}"
        if base not in tools:
            return base
        suffix = hashlib.sha256(f"{server}\0{original}".encode()).hexdigest()[:8]
        name = f"{base}_{suffix}"
        counter = 2
        while name in tools:
            name = f"{base}_{suffix}_{counter}"
            counter += 1
        return name

    def _callable(self, server_name: str, tool_name: str):
        def call(**arguments):
            server = self.servers[server_name]
            with server.lock:
                self._ensure(server)
                if tool_name not in server.tools:
                    raise ValueError("MCP tool is unavailable")
            result = self._request(server, "tools/call", {
                "name": tool_name, "arguments": arguments})
            if result.get("isError"):
                raise RuntimeError(self._content(result))
            return self._content(result)
        call.__name__ = f"mcp_{server_name}_{tool_name}"
        return call

    @staticmethod
    def _content(result: dict) -> str:
        parts = []
        for item in result.get("content", []):
            if not isinstance(item, dict):
                continue
            if item.get("type") == "text":
                parts.append(str(item.get("text") or ""))
            else:
                parts.append(json.dumps(item, ensure_ascii=False))
        if result.get("structuredContent") is not None:
            parts.append(json.dumps(result["structuredContent"], ensure_ascii=False, indent=2))
        return "\n".join(part for part in parts if part) or "(MCP вернул пустой результат)"

    def _request(self, server: Server, method: str, params: dict) -> dict:
        with server.lock:
            request_id = server.next_id
            server.next_id += 1
            response: queue.Queue = queue.Queue(maxsize=1)
            server.pending[request_id] = response
            self._write(server, {"jsonrpc": "2.0", "id": request_id,
                                 "method": method, "params": params})
        try:
            message = response.get(timeout=server.timeout)
        except queue.Empty as error:
            server.pending.pop(request_id, None)
            raise TimeoutError(f"MCP {server.name}: {method} дольше {server.timeout:g} с") from error
        if isinstance(message, BaseException):
            raise ConnectionError(str(message)) from message
        if message.get("error"):
            raise RuntimeError(f"MCP {server.name}: {message['error']}")
        return message.get("result") or {}

    def _notify(self, server: Server, method: str, params: dict) -> None:
        self._write(server, {"jsonrpc": "2.0", "method": method, "params": params})

    @staticmethod
    def _write(server: Server, message: dict) -> None:
        if server.process is None or server.process.poll() is not None or server.process.stdin is None:
            raise ConnectionError(f"MCP {server.name} не запущен")
        server.process.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
        server.process.stdin.flush()

    def _read_loop(self, server: Server) -> None:
        process = server.process
        if process is None or process.stdout is None:
            return
        try:
            for line in process.stdout:
                try:
                    message = json.loads(line)
                except json.JSONDecodeError:
                    continue
                request_id = message.get("id")
                if request_id is not None and (target := server.pending.pop(request_id, None)):
                    target.put(message)
        finally:
            error = ConnectionError(f"MCP {server.name} завершился")
            for target in list(server.pending.values()):
                target.put(error)
            server.pending.clear()

    @staticmethod
    def _stop(server: Server) -> None:
        process, server.process = server.process, None
        server.tools.clear()
        if process is None or process.poll() is not None:
            return
        process.terminate()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
