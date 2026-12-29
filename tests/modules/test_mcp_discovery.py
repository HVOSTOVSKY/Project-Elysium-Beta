"""Exercise repeated tool discovery against an isolated stdio server."""

import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from shutil import copytree

from ely.app import App
from ely.core.scope import reset_role, set_role
from ely.kernel import Config

SERVER = r"""
import json
import sys

for line in sys.stdin:
    request = json.loads(line)
    method = request["method"]
    if "id" not in request:
        continue
    if method == "initialize":
        result = {"protocolVersion": request["params"]["protocolVersion"], "capabilities": {"tools": {}}}
    elif method == "tools/list":
        result = {"tools": [{"name": n, "inputSchema": {"type": "object", "properties": {}}}
                            for n in ["local-echo", "local_echo"]]}
    elif method == "tools/call":
        result = {"content": [{"type": "text", "text": request["params"]["name"]}]}
    else:
        raise ValueError(method)
    print(json.dumps({"jsonrpc":"2.0","id":request["id"],"result":result}),flush=True)
"""


def test_mcp_registration_is_stable_across_searches_and_name_collisions(tmp_path):
    server = tmp_path / "echo.py"
    server.write_text(SERVER, encoding="utf-8")
    cfg = Config.load(tmp_path / "ely.toml")
    cfg.mcp = {
        "servers": {
            "demo": {
                "command": sys.executable,
                "args": ["-I", "-B", str(server)],
                "risk": "safe",
            }
        }
    }
    for folder in (
        "modules/development/mcp",
        "modules/agent/toolbox",
        "plugins/router",
        "plugins/models",
    ):
        copytree(folder, tmp_path / "plugins" / Path(folder).name)
    with closing(App(cfg)) as app:
        entry = app.registry.plugins["mcp"]
        plugin = entry.instance
        server = plugin.servers["demo"]
        find = app.registry.tools["tool_search"].fn
        token = set_role("guest")
        try:
            find("local-echo")
            assert server.process is None
        finally:
            reset_role(token)
        find("local-echo")
        names = list(entry.tools)
        assert len(set(names)) == len(names) == 2
        assert [app.registry.tools[n].fn() for n in names] == [
            "local-echo",
            "local_echo",
        ]
        find("demo")
        assert names == entry.tools
        with ThreadPoolExecutor(max_workers=4) as pool:
            assert all(
                found == names for found in pool.map(plugin.discover, ["demo"] * 8)
            )
        assert entry.tools == names
        server.tools.pop("local-echo")
        server.tools["local_echo"]["description"] = "new description"
        assert plugin.discover() == names[1:]
        assert names[0] not in app.registry.tools
        assert entry.tools == names[1:]
        assert "new description" in app.registry.tools[names[1]].description
    assert server.process is None
