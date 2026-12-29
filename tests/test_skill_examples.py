"""Check the example calls Eliza reads against the public tool implementations."""

import ast
import re
from pathlib import Path

import pytest

from modules.agent.skills.library import parse

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = {
    "code-reading": (
        "project_map",
        "where_is",
        "code_deps",
        "code_impact",
        "read_file",
    ),
    "code-review": ("git_diff", "where_is", "verify_code", "code_review"),
    "data-analysis": ("sandbox_run", "sandbox_write"),
    "elysium-craft": ("read_file", "search_files", "verify_code"),
    "gm-campaign": ("gm_list", "gm_select", "gm_state", "gm_party", "gm_create", "gm_campaign_create"),
    "gm-system-dev": ("selfdev_search", "selfdev_read", "selfdev_test"),
    "http-integration": ("sandbox_run", "verify_code"),
    "image-prompting": ("image_registry", "image_prompting", "imagine"),
    "llama-tuning": (
        "model_status",
        "engine_status",
        "trace_show",
        "resources",
        "log_search",
    ),
    "long-task": ("goal_status", "goal_step_done", "goal_step_failed"),
    "nightly-tests": ("list_dir", "search_files", "read_file"),
    "presentation-design": ("design_list", "design_new", "design_look", "design_deck"),
    "project-workflow": ("goal_status", "goal_project_stage", "goal_project_review", "goal_finish"),
    "python-craft": ("sandbox_test", "verify_code", "sandbox_run"),
    "refactoring": ("git_diff", "verify_code"),
    "security-review": ("where_is", "code_impact", "git_diff", "search_files"),
    "self-diagnosis": ("trace_last", "trace_show", "engine_status", "health_report"),
    "self-improve": ("coding_practice", "selfdev_search", "selfdev_read", "selfdev_diff", "selfdev_check"),
    "shell-linux": ("resources", "health_report"),
    "sqlite-craft": ("sandbox_run", "search_files"),
    "web-frontend": ("design_new", "design_save", "design_look", "verify_code"),
    "daily-planning": (
        "reminder_add",
        "schedule_list",
        "schedule_add",
        "evening_setup",
        "schedule_remove",
    ),
    "gamesmith-guide": ("gamesmith",),
    "memory-hygiene": ("recall", "memory_update", "memory_waiting", "forget"),
    "music-composer": (
        "music_instrument",
        "music_midi",
        "music_history",
        "music_show",
        "music_listen",
        "music_ace",
        "music_write",
        "music_chord",
    ),
    "skill-authoring": ("skill_search", "skill_check", "skill_stats", "skill_feedback"),
    "skill-assessment": ("skill_feedback",),
    "voice-workflow": ("say_aloud", "transcribe_audio"),
    "ui-ux-design": ("design_new", "design_save", "design_look"),
    "git-workflow": ("git_status", "git_diff", "git_review", "git_log", "verify_code", "git_commit"),
    "performance": ("trace_last", "trace_show", "sandbox_run"),
    "debugging": ("log_search", "search_files", "sandbox_run", "sandbox_test"),
    "studio-workflow": ("studio_assets", "studio_transfer", "studio_sketch", "studio_sketch_status"),
    "testing": ("sandbox_test", "verify_code"),
    "code-ladder": ("verify_code", "code_review"),
    "web-research": ("kb_add",),
}


@pytest.fixture(scope="module")
def contracts():
    wanted = set().union(*EXAMPLES.values())
    for guide in (ROOT / "bundled_skills").glob("*/SKILL.md"):
        wanted.update(parse(guide).tools)
    result = {}
    for folder in ("plugins", "modules"):
        for path in (ROOT / folder).rglob("*.py"):
            if "tests" in path.parts:
                continue
            source = path.read_text()
            if "@tool" not in source:
                continue
            for node in ast.walk(ast.parse(source)):
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                for d in node.decorator_list:
                    if not isinstance(d, ast.Call) or ast.unparse(d.func).split(".")[-1] != "tool":
                        continue
                    alias = next((kw.value for kw in d.keywords if kw.arg == "name"), None)
                    name = ast.literal_eval(alias) if alias else node.name
                    if name in wanted:
                        result.setdefault(name, []).append(node.args)
    return result


@pytest.mark.parametrize("name", EXAMPLES)
def test_guide_examples_match_registered_arguments(name, contracts):
    skill = parse(ROOT / "bundled_skills" / name / "SKILL.md")
    seen = set()
    for example in re.findall(r"`([a-z_]+\([^\n`]*\))`", skill.body):
        call = ast.parse(example, mode="eval").body
        assert isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
        tool = call.func.id
        assert tool in skill.tools and tool in contracts, example
        assert not call.args and all(k.arg for k in call.keywords), example
        keys = {k.arg for k in call.keywords}
        assert len(keys) == len(call.keywords)
        for args in contracts[tool]:
            positional = [p.arg for p in args.args if p.arg != "self"]
            required = set(positional[: len(positional) - len(args.defaults)])
            required.update(
                p.arg
                for p, d in zip(args.kwonlyargs, args.kw_defaults, strict=True)
                if d is None
            )
            assert (
                required <= keys <= set(positional) | {p.arg for p in args.kwonlyargs}
            ), example
        seen.add(tool)
    assert set(EXAMPLES[name]) <= seen


def test_all_stock_tool_requests_have_a_public_implementation(contracts):
    for guide in (ROOT / "bundled_skills").glob("*/SKILL.md"):
        skill = parse(guide)
        assert set(skill.tools) <= contracts.keys(), skill.name


def test_image_guide_distinguishes_chat_and_game_frames():
    guide = parse(ROOT / "bundled_skills/image-prompting/SKILL.md")
    assert "gm_portrait" in guide.body
    assert "render=True" in guide.body
    assert "imagine_draw()" not in guide.body
    assert "slider" in guide.body and "CFG 1" in guide.body
    assert "gm_portrait" not in guide.tools


def test_scaffold_checks_for_optional_sandbox():
    guide = parse(ROOT / "bundled_skills/app-scaffold/SKILL.md")
    assert "sandbox_test" in guide.body and "sandbox_pip" in guide.body
    assert not guide.tools


def test_stock_sections_resolve_to_their_own_heading():
    skills = sorted((ROOT / "bundled_skills").glob("*/SKILL.md"))
    assert skills
    for path in skills:
        skill = parse(path)
        assert skill is not None, path
        for heading in skill.sections():
            match = skill.section(heading)
            assert match and match.splitlines()[0].lstrip("# ").strip() == heading, (skill.name, heading)


def test_exact_section_precedes_substring_and_keeps_subsections(tmp_path):
    path = tmp_path / "SKILL.md"
    path.write_text(
        "---\nname: sample\ndescription: Section lookup\n---\n"
        "# Checklist for the trip\nOverview\n"
        "## Trip\nPack\n### Documents\nPassport\n## Return\nUnpack\n",
        encoding="utf-8",
    )
    skill = parse(path)
    assert skill.section(" TRIP ") == "## Trip\nPack\n### Documents\nPassport"
    assert skill.section("docu") == "### Documents\nPassport"
    assert skill.section("missing") == ""


def test_imagine_edit_and_reference_paths():
    skill = parse(ROOT / "bundled_skills/image-prompting/SKILL.md")
    edit = skill.section("Edit a photo or reuse a reference")
    assert "edit=True" in edit and "from_last_image=True" in edit
    assert all(mode in edit for mode in ("style", "character", "structure"))
    assert "image_prompting" in edit and "queue" in edit


def test_training_and_transfer_examples_reuse_one_solution():
    guide = parse(ROOT / "bundled_skills/self-improve/SKILL.md")
    calls = re.findall(r"`(coding_practice\([^\n`]*\))`", guide.body)
    steps = [{k.arg: ast.unparse(k.value) for k in ast.parse(c, mode="eval").body.keywords} for c in calls]
    assert len(steps) == 3 and "code" not in steps[0]
    assert [s.pop("phase") for s in steps[1:]] == ["'training'", "'transfer'"]
    assert steps[1] == steps[2] and steps[0]["case"] == steps[1]["case"]


def test_score_examples_bound_edits_and_keep_audio_local():
    guide = parse(ROOT / "bundled_skills/music-composer/SKILL.md")
    examples = re.findall(r"`(music_\w+\([^\n`]*\))`", guide.body)
    edits = []
    for example in examples:
        call = ast.parse(example, mode="eval").body
        args = {k.arg: k.value for k in call.keywords}
        if call.func.id in ("music_listen", "music_midi", "music_ace"):
            assert ast.literal_eval(args["send"]) is False
        if call.func.id == "music_write" and ast.literal_eval(args["mode"]) == "replace":
            edits.append(ast.literal_eval(args["bars"]))
    assert edits and all(edits)


@pytest.mark.parametrize(
    "name, heading, expected",
    [
        ("nightly-tests", "Check the date before reporting a result", ("health/morning.json", "tests_day", "tests.at", "suite", "installed")),
        ("code-reading", "Trace an Elysium startup", ("src/ely/cli.py", "cmd_serve", "serve.lock", "src/ely/run.py", "launch")),
        ("python-craft", "Test a worker with two callers", ("current_scope", "copy_context", "ThreadPoolExecutor", "reset_scope")),
        ("sqlite-craft", "Check full-text search after a change", ("fts_query", "sqlite3.Row", "MATCH ?", "DELETE", "UPDATE", "INSERT")),
        ("skill-authoring", "Test an upgrade without losing edits", ("bundled_skills", "SKILL.md", "attachment", "draft", "feedback")),
        ("debugging", "Reproduce a failure in the application", ("sandbox_test", "exit", "revision", "fixture")),
    ],
)
def test_practical_recipe(name, heading, expected):
    skill = parse(ROOT / "bundled_skills" / name / "SKILL.md")
    section = skill.section(heading)
    assert section and all(item in section for item in expected)


@pytest.mark.parametrize("name,resource,markers", [
    ("llama-tuning", "flags.md", ("KV self size", "prompt eval time", "eval time", "failed to mlock")),
    ("python-craft", "checklist.md", ("os.replace", "shell=False", "copy_context", "lambda", "is None")),
    ("presentation-design", "lib/README.md", ("interactions.js", "prefers-reduced-motion", "tokens.css", "single HTML file")),
])
def test_attachment_recipes(name,resource,markers):
    content=(ROOT/"bundled_skills"/name/resource).read_text()
    for marker in markers:
        assert marker in content
