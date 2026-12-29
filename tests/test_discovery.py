"""Verify bundled skill discovery and workstation navigation from the installed profile."""

import re
from pathlib import Path

from ely.i18n import LANGUAGES, pack
from modules.agent.abilities.plugin import desktop_sections, installed_sections

ROOT = Path(__file__).resolve().parents[1]


def test_bundled_skills_have_prompt_triggers():
    files = sorted((ROOT / "bundled_skills").glob("*/SKILL.md"))
    assert len(files) >= 48
    assert {"nightly-tests", "gamesmith-guide", "studio-workflow"} <= {f.parent.name for f in files}
    missing = []
    for file in files:
        meta = file.read_text(encoding="utf8").split("---", 2)[1]
        if not re.search(r"^tags:[ \t]+\S", meta, re.MULTILINE):
            missing.append(file.parent.name)
    assert not missing


def test_workstation_navigation_in_all_locales():
    src = ROOT / "desktop/app"
    main = (src / "src/main.rs").read_text(encoding="utf8")
    ui = (src / "ui/app.slint").read_text(encoding="utf8")
    for lang in LANGUAGES:
        labels = pack(lang)["workstation"]
        parsed = desktop_sections(main, ui, labels)
        assert parsed == installed_sections(labels)
        assert [title for title, _ in parsed] == [
            labels[key]
            for key in ("home", "chat", "game", "studio", "memory", "system")
        ]
        studio = dict(parsed)[labels["studio"]]
        assert {
            labels[key]
            for key in ("design", "music", "video", "images", "compose", "voice")
        } <= set(studio)
        assert labels["habits"] in dict(parsed)[labels["memory"]]
        assert labels["work_tab"] in dict(parsed)[labels["memory"]]
        assert labels["diagnostics"] in dict(parsed)[labels["system"]]


def test_skill_dependencies_in_standard_profile(tmp_path, monkeypatch):
    from contextlib import closing

    from test_workstation_port import prepare

    from ely.app import App
    from ely.workstation import executable_name

    cfg = prepare(tmp_path, monkeypatch, "skills abilities")
    with closing(App(cfg)) as app:
        skills = app.registry.plugins["skills"].instance
        assert "read_file" in skills.find("elysium-craft").tools
        assert "selfdev_test" in skills.find("gm-system-dev").tools
        assert "gm_list" in skills.find("gm-campaign").tools
        assert "performance" in skills.find("llama-tuning").requires
        assert "code-review" in skills.find("security-review").requires
        assert "health_report" in skills.find("shell-linux").tools
        assert "read_file" not in app.registry.tools
        assert (
            "read_file"
            in skills.skill_load("elysium-craft").split(
                pack("ru")["prompt"]["skill_missing"]
            )[1]
        )
        assert "read_file" not in app.registry.tools
        binary = tmp_path / "bin" / executable_name()
        binary.parent.mkdir(exist_ok=True)
        binary.touch()
        panel = app.registry.plugins["abilities"].instance._panel()
        assert "Дизайн" in dict(panel)["Студия"]
