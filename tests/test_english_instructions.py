"""Verify the shared model-facing language without constraining user content."""

import ast
import io
import re
import tokenize
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CYRILLIC = re.compile("[А-Яа-яЁё]")


def test_plugin_instructions():
    failures = []
    manifests = [*ROOT.glob("plugins/*/plugin.toml"), *ROOT.glob("modules/*/*/plugin.toml")]
    assert len(manifests) >= 50
    for manifest in manifests:
        label = tomllib.loads(manifest.read_text(encoding="utf8"))["description"]
        if CYRILLIC.search(label):
            failures.append(str(manifest.relative_to(ROOT)))
        for file in manifest.parent.glob("*.py"):
            for node in ast.walk(ast.parse(file.read_text(encoding="utf8"))):
                if not isinstance(node, ast.Call) or getattr(node.func, "id", "") != "tool":
                    continue
                if node.args and isinstance(node.args[0], ast.Constant):
                    label = node.args[0].value
                    if CYRILLIC.search(label):
                        failures.append(f"{file.relative_to(ROOT)}:{node.lineno}")
    assert not failures, failures[:8]


def test_shared_skill_instructions():
    from ely.i18n import RUSSIAN_SKILLS
    from modules.agent.skills.library import Library, contract_of

    shared = Library(ROOT / "bundled_skills", exclude=RUSSIAN_SKILLS).all()
    assert len(shared) == 43
    for skill in shared:
        assert not CYRILLIC.search(skill.body + skill.description), skill.name
        assert contract_of(skill.body), skill.name
        assert skill.tags, skill.name


def test_internal_prompts_use_english():
    from modules.agent.goals.execution import PLANNER
    from modules.agent.memory.plugin import DISTILL_PROMPT
    from modules.agent.pulse.plugin import ASK, parse_note
    from modules.studio.design.assistant import _INSTRUCTION
    from modules.studio.music import studio_assistant as studio

    for prompt in (PLANNER, DISTILL_PROMPT, ASK, _INSTRUCTION,
                   studio._PRODUCER, studio._SOUND, studio._MASTER, studio._COMMAND, studio._MIDI):
        assert not CYRILLIC.search(prompt)
    assert parse_note("Intent: Build\nLink: —\nRisk: Race") == parse_note(
        "Делает: Build\nСвязь: —\nПодвох: Race"
    ) == {"intent": "Build", "link": "", "risk": "Race"}


def test_internal_tasks_and_previous_initiatives():
    from types import SimpleNamespace

    from ely.core.honesty import CLAIM_DEMAND, PROMISE_DEMAND, STEP_DEMAND
    from ely.core.initiative import initiative_turn
    from modules.development.selfdev.plugin import WORK
    from plugins.will.pastimes import GAME_OPENER
    from plugins.will.plugin import DRAW, OPENER

    for message in (CLAIM_DEMAND, PROMISE_DEMAND, STEP_DEMAND):
        assert not CYRILLIC.search(message)
    assert "English" in WORK
    cfg = SimpleNamespace(agent=SimpleNamespace(max_turns=12, max_tool_calls=14, turn_timeout=320))
    agent = SimpleNamespace(cfg=cfg, tool_allowlist=None)
    for text, drawing in [
        (OPENER, False), (DRAW, True), (GAME_OPENER, False),
        ("[Служебно: ты сама решила заговорить первой", False),
        ("[Служебно: ты сама решила не писать, а нарисовать картинку", True),
        ("[Служебно: хозяин недавно закончил играть.", False),
    ]:
        with initiative_turn(agent, text):
            assert agent.cfg.agent.max_turns == 3
            assert ("imagine" in agent.tool_allowlist) == drawing
            assert "execute_code" not in agent.tool_allowlist
        assert agent.cfg is cfg and agent.tool_allowlist is None


def test_screen_and_memory_respect_language(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from ely.i18n import response_language
    from modules.agent.memory.extract import EXTRACT_SCHEMA, harvest
    from modules.integrations.desktop import plugin as desktop

    sent = []

    def chat(messages, **kwargs):
        sent.append(messages[0]["content"])
        return SimpleNamespace(content="[]")

    agent = desktop.DesktopPlugin.__new__(desktop.DesktopPlugin)
    agent.app = SimpleNamespace(llm=SimpleNamespace(chat=chat))
    monkeypatch.setattr(desktop.subprocess, "run", lambda *a, **kw: SimpleNamespace(stdout=b"shot"))
    for code, language in [("en", "English"), ("ja", "Japanese"), ("zh", "Simplified Chinese"), ("ru", "Russian")]:
        agent.ctx = SimpleNamespace(cfg=SimpleNamespace(locale=code))
        agent._look(tmp_path / "sample.png", "")
        assert language in sent[-1][0]["text"]
        harvest(agent.app.llm, "[user] I build synthesizers.", language=response_language(agent.ctx.cfg))
        assert language in sent[-1]
        assert "I build synthesizers." in sent[-1]
        assert all(key in sent[-1] for key in EXTRACT_SCHEMA["items"]["required"])


def test_shared_core_documentation():
    targets = [
        "bundled_skills", "desktop", "distribution", "gamesmith", "locales",
        "modules", "plugins", "scripts", "src", "tests", "tools",
    ]
    files = [*ROOT.glob("*.py")]
    for directory in targets:
        files.extend((ROOT / directory).rglob("*.py"))
    failures = []
    for file in files:
        path = file.relative_to(ROOT)
        if "vendor" in path.parts:
            continue
        source = file.read_text(encoding="utf8")
        if not CYRILLIC.search(source):
            continue
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                if CYRILLIC.search(ast.get_docstring(node) or ""):
                    failures.append(f"{path}:{node.body[0].lineno} docstring")
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            if token.type == tokenize.COMMENT and CYRILLIC.search(token.string):
                failures.append(f"{path}:{token.start[0]} comment")
    assert not failures, failures[:8]
