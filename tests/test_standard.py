"""Exercise a clean default profile from outside the repository."""

import json
import os
import subprocess
import sys

import pytest

import install as installer
from ely.i18n import RUSSIAN_SKILLS


def test_defaults_cover_all_assistant_families():
    root = installer.ROOT
    expected = set()
    for group in (
        "agent",
        "memory",
        "diagnostics",
        "integrations",
        "companion",
        "development",
    ):
        for manifest in (root / "modules" / group).glob("*/plugin.toml"):
            name = manifest.parent.name
            expected.add(
                {"desktop": "desktop_control", "web": "web_search"}.get(name, name)
            )
    assert expected <= set(installer.STANDARD)
    assert set(installer.STANDARD) - expected == {
        "voice",
        "models",
        "router",
        "will",
        "verify",
        "local_web",
    }
    assert len(installer.STANDARD) == len(set(installer.STANDARD))
    for key in ("gm", "music", "gamesmith", "stt", "tts", "imagine", "avatar"):
        assert key not in installer.STANDARD


def test_selection():
    def choose(*argv):
        return installer.options(["--yes", "--model", "fixture", *argv])

    a = choose("--add", "gm,desktop_control", "--without", "rss")
    assert "desktop" not in a.disabled and "shell" in a.disabled
    assert {"memory", "gm", "desktop_control"} <= set(a.modules)
    assert "rss" not in a.modules
    assert choose("--modules", "standard,gm").modules == choose("--add", "gm").modules
    assert choose("--modules", "gm").modules == ["gm"]
    assert choose("--modules", "core").services == []
    with pytest.raises(ValueError):
        choose("--without", "verify")
    with pytest.raises(ValueError):
        choose("--without", "unknown")


def test_installed_standard_reopens_skills_and_goals(tmp_path):
    home = tmp_path / "Стандарт 家"
    assert installer.main(["--yes", "--model", "fixture", "--home", str(home)]) == 0
    names = {installer.GRAPH[k].get("plugin", k) for k in installer.STANDARD if k != "voice"}
    assert {p.name for p in (home / "plugins").iterdir()} == names
    assert not (home / "deps").exists() or not list((home / "deps").iterdir())
    bundled = installer.ROOT / "bundled_skills"
    target = home / "plugins/skills/bundled"
    files = [
        p.relative_to(bundled)
        for p in bundled.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
        and p.relative_to(bundled).parts[0] not in RUSSIAN_SKILLS
    ]
    for p in files:
        assert (target / p).read_bytes() == (bundled / p).read_bytes()
    wanted = sorted(p.parent.name for p in files if p.name == "SKILL.md")
    check = """
import sys, json
from contextlib import closing
from pathlib import Path
sys.path[:0] = [str(Path.cwd() / "lib"), str(Path.cwd())]
from ely.app import App
with closing(App()) as app:
    reg = app.registry
    assert set(app.cfg.plugins.disabled) == {"shell", "fs", "git", "mcp", "desktop", "selfdev", "sandbox"}
    assert all(bool(e.instance) != (k in app.cfg.plugins.disabled) for k,e in reg.plugins.items())
    assert {"skill_load", "goal_start", "memory_about", "health_report", "rss_news","now"} <= reg.tools.keys()
    assert not {"run_shell", "gamesmith", "write_file", "read_file"} & reg.tools.keys()
    services = set(app.cfg.raw_sections["services"]["enabled"])
    assert set(app.start_background(only=services)) == services == {"daily","scheduler","goals","watchdog","habits"}
    skills = reg.plugins["skills"].instance
    assert sorted(s.name for s in skills.all()) == json.loads(sys.argv[1])
    for skill in skills.all():
        assert skill.body.strip()[:25] in skills.skill_load(skill.name), skill.name
    if sys.argv[2] == "start":
        import socket
        from unittest.mock import patch
        from ely.conversation import Conversations
        from ely.core.llm import LLM, Reply, ToolCall
        turns, plans = [], []
        def respond(self, messages, tools=None, **kwargs):
            if not tools:
                schema = kwargs.get("response_format", {}).get("json_schema", {}).get("schema", {})
                if "code_route" in schema.get("properties", {}):
                    plans.append(json.loads(messages[-1]["content"])["request"])
                    return Reply(content=json.dumps({"kind":"chat"}), finish="stop")
                return Reply(content="{}", finish="stop")
            turns.append(messages[-1]["role"])
            if len(turns) == 1:
                assert "skill_load" in [tool["function"]["name"] for tool in tools]
                return Reply(tool_calls=[ToolCall("guide","skill_load",{"name":"gm-system-dev"})],
                             finish="tool_calls")
            assert "initiative.sync" in str(messages)
            return Reply(content="Guide loaded.", finish="stop")
        with patch.object(LLM,"count",lambda self,t:len(t)//3), patch.object(LLM,"chat",respond), patch.object(socket.socket,"connect",side_effect=OSError("offline")), closing(Conversations(app)) as chat:
            result = chat.reply("default","Read the gm-system-dev skill.",local=True)
            assert plans == ["Read the gm-system-dev skill."]
            assert result == "Guide loaded." and turns == ["user","tool"]
    memory = reg.plugins["memory"].instance
    rss = reg.plugins["rss"].instance
    watchdog = reg.plugins["watchdog"].instance
    from io import BytesIO
    from unittest.mock import patch
    feed = b"<rss><channel><item><title>Atlas studio</title><link>https://example.invalid/mix</link></item></channel></rss>"
    rss.feeds = ["https://example.invalid/feed"]
    with patch("urllib.request.urlopen", return_value=BytesIO(feed)):
        news = rss.rss_news()
    assert ("Atlas studio" in news) == (sys.argv[2] == "start")
    with patch.object(watchdog, "measure", return_value={"disk_home": 42.0}):
        assert "42" in watchdog.health_report()
    if sys.argv[2] == "start":
        memory.remember("Nebula rehearsal is on Saturday")
    assert "Saturday" in memory.recall("Nebula", how="words")
    goals = reg.plugins["goals"].instance
    if sys.argv[2] == "start":
        goals.goal_start("Atlas fixture", "Check the template\\nSave the chart")
        path = skills.find("llama-tuning").path
        path.write_text(path.read_text(encoding="utf8")+"\\nPersonal fixture", encoding="utf8")
    else:
        assert "Personal fixture" in skills.skill_load("llama-tuning")
    assert "Atlas fixture" in goals.goal_status(), goals.goal_status()
"""
    env = dict(os.environ, ELY_HOME=str(home), HOME=str(tmp_path))
    for phase in ("start", "restart"):
        subprocess.run(
            [sys.executable, "-I", "-B", "-c", check, json.dumps(wanted), phase],
            cwd=home,
            env=env,
            timeout=60,
            check=True,
        )
    build = home / "skills/core/presentation-design/lib/_src/_build.py"
    subprocess.run(
        [sys.executable, "-I", "-B", str(build)], cwd=home, check=True, timeout=20
    )
    for name in ("styles", "effects", "components", "charts", "svg-effects"):
        assert (build.parents[1] / (name + ".html")).stat().st_size > 10000


def test_launcher_stub_cannot_meet_port_check(tmp_path):
    from tools.compare_public import companions, coverage

    source = tmp_path / "source"
    target = tmp_path / "target"
    for root in (source, target):
        (root / "gamesmith").mkdir(parents=True)
        (root / "gamesmith/__main__.py").write_text("pass")
    assert not companions(target)["gamesmith"]
    (source / "gamesmith/ui.py").write_text("class Window:\n    def show(self): pass")
    summary = coverage({"source": source, "installed": source, "public": target})
    assert summary["GameSmith"]["definitions"]["unmatched"] == 1
    assert summary["GameSmith"]["files"]["unmatched"] == 1


def test_channel_services():
    def choose(*args):
        return installer.options(["--yes", "--model", "fixture", *args])

    assert "habits" in choose().services
    assert "briefing" not in choose().services
    assert "telegram_tools" not in choose().modules
    direct = choose("--channels", "telegram")
    assert "telegram_tools" in direct.modules and "briefing" in direct.services
    mini = choose("--channels", "miniapp")
    assert {"telegram_tools", "miniapp_studio"} <= set(mini.modules)
    assert "briefing" not in choose("--channels", "telegram", "--without", "briefing").services
    assert choose("--channels", "telegram", "--modules", "core").modules == ["core"]


@pytest.mark.parametrize("client", ["telegram", "miniapp"])
def test_standard_telegram_reminder_delivery(client, tmp_path, monkeypatch):
    home = tmp_path / client
    monkeypatch.setenv("ELY_TELEGRAM_TOKEN", "fixture")
    args = [
        "--yes", "--model", "fixture", "--home", str(home), "--locale", "ru",
        "--channels", client, "--telegram-users", "72", "--origin", "https://example.invalid",
    ]
    assert installer.main(args) == 0
    check = """
import sys,os
from pathlib import Path
from unittest.mock import patch
from contextlib import closing
root=Path.cwd()
os.environ['ELY_HOME']=str(root)
sys.path[:0]=[str(root/'lib'),str(root)]
from ely.app import App
from ely.conversation import Conversations
from ely.channels import Transport
from datetime import datetime,timedelta
with patch("socket.socket.connect",side_effect=AssertionError("network")), closing(App()) as app,closing(Conversations(app)) as chat:
 names=set(app.cfg.raw_sections["services"]["enabled"])
 assert "briefing" in names and all(name in app.registry.services for name in names)
 channel=Transport(chat,"telegram",{"users":["72"]},"fixture")
 assert channel.rich and not channel.rich.notifications and not channel.rich.attachments
 assert not channel.rich.tg.admin_chats and channel.rich.role_of("72")=="guest"
 assert (sys.argv[1]=="miniapp")==("miniapp" in app.registry.services)
 sent=[]
 def send(chat, text, **kw):
    sent.append((chat,text))
    return {"message_id":1}
 channel.rich.bot.send=send
 channel.api=lambda *a, **kw: {"ok": True, "result": {"message_id": 1}}
 channel.deliver(10,'72','72','Напомни через 3 минуты проверить микс')
 due=datetime.now().astimezone()+timedelta(minutes=6)
 assert [row["scope"] for row in app.store.daily_due(due.timestamp())] == ["telegram:72"]
 daily=app.registry.services["daily"]
 daily.tick(due)
 daily.tick(due)
 assert sent==[(72,"Напоминание: проверить микс")],sent
 assert not app.store.daily_due(due.timestamp())
"""
    subprocess.run(
        [sys.executable, "-I", "-B", "-c", check, client],
        cwd=home,
        env=dict(os.environ, HOME=str(tmp_path)),
        check=True,
        timeout=60,
    )


def test_skipped_channel_does_not_leave_background_services(tmp_path, monkeypatch):
    import tomllib

    home = tmp_path / "web"
    monkeypatch.delenv("ELY_TELEGRAM_TOKEN", raising=False)
    args = [
        "--yes", "--model", "fixture", "--home", str(home),
        "--channels", "web,telegram", "--telegram-users", "72", "--skip-unavailable",
    ]
    assert installer.main(args) == 0
    config = tomllib.loads((home / "ely.toml").read_text(encoding="utf8"))
    assert config["clients"]["enabled"] == ["web"]
    assert "briefing" not in config["services"]["enabled"]
    assert not (home / "plugins/telegram").exists()


@pytest.mark.parametrize(
    ("answer", "args", "standard"),
    [("gm", [], True), ("standard,gm", [], True), ("core,gm", [], False),
     ("", ["--modules", "gm"], False)],
)
def test_wizard_preserves_assistant_when_adding_modules(monkeypatch, answer, args, standard):
    values = iter(["ru", "", "", "", "n", "ollama", "", "fixture", "", "web", answer, ""])
    monkeypatch.setattr("builtins.input", lambda _: next(values))
    profile = installer.options(args)
    assert "gm" in profile.modules
    assert profile.standard == standard
    if standard:
        assert set(installer.STANDARD) <= set(profile.modules)
        assert "shell" in profile.disabled
        assert "goals" in profile.services
    else:
        assert set(profile.modules) <= {"core", "gm"}


def test_catalog_adds_standard_to_core_without_losing_gm_or_preferences(tmp_path, monkeypatch):
    import hashlib
    import tomllib

    from ely.catalog import select
    from tools.package_modules import build_catalog

    home = tmp_path / "profile"
    args = ["--yes", "--model", "fixture", "--home", str(home), "--modules", "gm,memory"]
    assert installer.main(args) == 0
    original = (home / "ely.toml").read_bytes() + b"\n# personal preferences\n"
    (home / "ely.toml").write_bytes(original)
    memory = home / "plugins/memory/plugin.py"
    memory.write_bytes(memory.read_bytes() + b"\n# local\n")
    before = memory.read_bytes()
    names = [installer.GRAPH[k].get("plugin", k) for k in installer.STANDARD]
    package = tmp_path / "catalog"
    build_catalog(names, package)
    source = package / "catalog.json"
    digest = hashlib.sha256(source.read_bytes()).hexdigest()

    def add(**kw):
        select(str(source), digest, ["standard"], home, **kw)

    add(dry_run=True)
    assert not (home / "plugins/skills").exists()
    assert (home / "ely.toml").read_bytes() == original
    archive = package / "skills.zip"
    valid = archive.read_bytes()
    archive.write_bytes(valid[:-1])
    with pytest.raises(ValueError):
        add()
    assert (home / "ely.toml").read_bytes() == original
    assert not (home / "plugins/goals").exists()
    archive.write_bytes(valid)
    add()
    assert (home / "ely.toml").read_bytes().startswith(original)
    assert (home / "plugins/gm/plugin.py").exists() and memory.read_bytes() == before
    assert (home / "plugins/skills/bundled/gm-system-dev/SKILL.md").exists()
    cfg = tomllib.loads((home / "ely.toml").read_text(encoding="utf8"))
    assert set(cfg["plugins"]["disabled"]) == {"git","desktop","mcp","shell","fs","selfdev","sandbox"}
    assert cfg["services"]["enabled"] == installer.DEFAULTS["services"]
    add()
    monkeypatch.setenv("ELY_HOME", str(home))
    from contextlib import closing

    from ely.app import App
    with closing(App()) as app:
        assert "voice" not in app.registry.plugins
        for k in set(names) - {"voice"}:
            entry = app.registry.plugins[k]
            assert bool(entry.instance) == (k not in cfg["plugins"]["disabled"]), k


def test_plugins_opt_in_offline_and_reopen(tmp_path):
    import tomllib

    home = tmp_path / "local 家"
    assert installer.main(["--yes", "--model", "fixture", "--home", str(home)]) == 0
    path = home / "ely.toml"
    original = path.read_bytes() + b"\n# personal\n"
    path.write_bytes(original)
    before = tomllib.loads(original.decode())

    def run(*args, code=0):
        result = subprocess.run(
            [sys.executable, "-I", "-B", "run.py", "plugins", *args],
            cwd=home,
            env={**os.environ, "ELY_HOME": str(home)},
            capture_output=True,
            text=True,
            timeout=45,
        )
        assert result.returncode == code, (result.stdout, result.stderr)
        return result.stdout + result.stderr

    assert "git" in run("enable", "selfdev", code=2)
    run("enable", "desktop_control", "git", "selfdev", "--dry-run")
    run("enable", "git", "bad_module", code=2)
    run("disable", "verify", code=2)
    assert path.read_bytes() == original
    run("enable", "desktop_control", "git", "selfdev")
    after = tomllib.loads(path.read_text(encoding="utf8"))
    assert set(after["plugins"]["disabled"]) == {"shell", "fs", "mcp", "sandbox"}
    assert path.read_bytes().endswith(b"# personal\n")
    assert {**after, "plugins": before["plugins"]} == before
    assert "selfdev" in run("disable", "git", code=2)
    assert "selfdev" in run()
    run("disable", "selfdev", "git", "desktop")
    assert set(
        tomllib.loads(path.read_text(encoding="utf8"))["plugins"]["disabled"]
    ) == set(before["plugins"]["disabled"])


def test_upgrade_keeps_existing_exclusions_and_config_comments(tmp_path):
    import tomllib

    from ely.catalog import standard_plan

    conf = tmp_path / "ely.toml"
    original = b'[plugins] # scope\r\ndisabled = [\r\n "rss", # no feeds\r\n]\r\n[services]\r\nenabled=[]\r\n'
    conf.write_bytes(original)
    spec = {
        "modules": ["git", "rss"],
        "disabled": ["git"],
        "services": [],
        "channels": {},
    }
    graph = {k: {"requires": []} for k in spec["modules"]}
    _, (old, updated) = standard_plan(
        spec, graph, ["standard"], tmp_path / "plugins", conf
    )
    assert old == original == conf.read_bytes()
    assert b"# no feeds\r\n" in updated
    cfg = tomllib.loads(updated.decode())
    assert set(cfg["plugins"]["disabled"]) == {"git", "rss"}
    assert cfg["services"]["enabled"] == []


def test_patch_exclusions_is_confined_to_plugin_table():
    import tomllib

    from ely.plugin_selection import patch_exclusions

    original = b'[plugins]\r\ndisabled = ["git", # git\r\n "shell" # shell\r\n]\r\n[services]\r\nenabled=[]\r\n'
    for targets in ([], ["git"], ["shell"], ["fs", "git"], ["mcp", "shell"]):
        edited = patch_exclusions(original, targets)
        assert tomllib.loads(edited.decode())["plugins"]["disabled"] == targets
        assert b"# git\r\n" in edited and b"# shell\r\n" in edited
    for raw in (b"", b"[plugins] # pref\r\ndirs = []\r\n"):
        assert tomllib.loads(patch_exclusions(raw, ["git"]).decode())["plugins"][
            "disabled"
        ] == ["git"]
    with pytest.raises(ValueError):
        patch_exclusions(
            b'[other]\ndisabled=["git"]\n[plugins]\ndisabled=["git"]\n', []
        )


@pytest.mark.parametrize("locale", installer.LANGUAGES)
def test_final_plan_groups_actual_modules_and_separates_access(locale, tmp_path, capsys):
    home = tmp_path / "profile"
    args = ["--locale", locale, "--model", "fixture", "--home", str(home), "--dry-run"]
    assert installer.main(args + ["--without", "rss", "--add", "gm,git"]) == 0
    output = capsys.readouterr().out.splitlines()
    labels = installer.pack(locale)["setup"]

    def row(key):
        return next(line for line in output if line.startswith(labels[key] + " "))

    assert "memory, habits" in row("group_memory")
    assert "watchdog" in row("group_diagnostics")
    assert "rss" not in row("group_integrations")
    assert "desktop_control" not in row("group_integrations")
    assert "desktop_control" in row("inactive") and "shell" in row("inactive")
    assert "git" in row("group_development") and "git" not in row("inactive")
    assert "gm" in row("group_extra") and "goals" in row("services")
    assert not home.exists()


def test_standard_respects_previously_disabled_dependencies(tmp_path, monkeypatch, capsys):
    import hashlib
    import tomllib
    from contextlib import closing

    from ely.app import App
    from ely.catalog import select
    from tools.package_modules import build_catalog

    home = tmp_path / "minimal"
    assert installer.main([
        "--yes", "--model", "fixture", "--home", str(home), "--modules", "verify,habits",
    ]) == 0
    config = home / "ely.toml"
    original = config.read_bytes() + b'\n[plugins]\ndisabled = ["verify", "habits"] # custom\n'
    config.write_bytes(original)
    names = [installer.GRAPH[k].get("plugin", k) for k in installer.STANDARD]
    package = tmp_path / "catalog"
    build_catalog(names, package)
    source = package / "catalog.json"
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    select(str(source), digest, ["standard"], home, dry_run=True)
    assert config.read_bytes() == original
    assert "goals · requires verify" in capsys.readouterr().out
    select(str(source), digest, ["standard"], home)
    upgraded = config.read_bytes()
    assert b"# custom" in upgraded
    cfg = tomllib.loads(upgraded.decode())
    monkeypatch.setenv("ELY_HOME", str(home))
    with closing(App()) as app:
        assert set(app.registry.plugins) == set(names) - {"voice"}
        for name, entry in app.registry.plugins.items():
            assert bool(entry.instance) == (name not in cfg["plugins"]["disabled"]), name
    assert {"verify", "habits", "goals"} <= set(cfg["plugins"]["disabled"])
    assert set(cfg["services"]["enabled"]) == {"daily", "scheduler", "watchdog"}
    select(str(source), digest, ["standard"], home)
    assert config.read_bytes() == upgraded


@pytest.mark.parametrize("flag,value", [("--add", "miniapp"), ("--modules", "standard,miniapp")])
def test_standard_client_selected_as_module_installs_assets(tmp_path, monkeypatch, flag, value):
    monkeypatch.setenv("ELY_TELEGRAM_TOKEN", "fixture")
    profile = tmp_path / "with-miniapp"
    args = [
        "--yes", "--model", "fixture", "--home", str(profile), "--locale", "en",
        "--channels", "telegram", "--telegram-users", "72", "--telegram-owner", "72",
        "--origin", "https://example.invalid", flag, value,
    ]
    assert installer.main(args) == 0
    script = profile / "plugins/miniapp/static/app.js"
    assert script.is_file()
    assert script.read_bytes() == (installer.ROOT / "modules/communications/miniapp/static/app.js").read_bytes()


def test_add_telegram_enables_standard_services_and_validates_owner():
    args = installer.options([
        "--yes", "--model", "fixture", "--add", "telegram",
        "--telegram-owner", "72", "--telegram-users", "72",
    ])
    assert args.channels == ["web", "telegram"]
    assert "briefing" in args.services
    assert args.modules.count("telegram_tools") == 1
