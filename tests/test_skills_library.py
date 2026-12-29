"""Cover the lifecycle of guides in a temporary public installation."""

from contextlib import closing
from types import SimpleNamespace

from test_workstation_port import prepare

from ely.app import App
from ely.core.scope import reset_scope, reset_session, set_scope, set_session
from modules.agent.skills.library import Library, render, split_frontmatter

BODY = "Verify the stored record, reopen it and compare the fields against the documented defaults. Check a recent version and a migrated one."


def write(root, folder, body=BODY, **fields):
    dest = root / folder / "SKILL.md"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(
        render(dict(name=dest.parent.name, stage="tested", **fields), body),
        encoding="utf-8",
    )
    return dest


def test_frontmatter():
    raw = "---\nname: demo\ndescription: >\n  First line ---\n  and second.\ntags:\n  - код\n  - проверки\ntools: [git_diff, verify_code]\n# note\nstage: tested\n---\n\nBody."
    meta, body = split_frontmatter(raw)
    assert meta["description"] == "First line --- and second."
    assert meta["tags"] == ["код", "проверки"]
    assert "verify_code" in str(meta["tools"]) and body == "Body."
    again, content = split_frontmatter(render(meta, body))
    assert (
        again["stage"] == "tested"
        and again["description"] == meta["description"]
        and content == body
    )


def test_library_rules(tmp_path):
    write(tmp_path, "core/longform", description="Standard")
    write(tmp_path, "personal/longform", description="Local")
    write(tmp_path, ".history/hidden")
    write(tmp_path, "_retired/retired")
    write(
        tmp_path,
        "agent/server-help",
        tools=["model_status"],
        created="2026-09-01",
        author="editor",
    )
    lib = Library(tmp_path)
    assert sorted(s.name for s in lib.all()) == ["longform", "server-help"]
    assert (
        "longform" in lib.duplicates() and lib.find("longform").description == "Local"
    )
    lib.write(lib.find("server-help"), meta={"stage": "draft"}, body=BODY + " More.")
    after = lib.find("server-help")
    assert (
        after.tools == ["model_status"]
        and after.meta["author"] == "editor"
        and after.meta["created"] == "2026-09-01"
    )
    (old,) = lib.history(after.name)
    lib.rollback(after.name, old.stem)
    assert lib.find(after.name).stage == "tested" and lib.find(after.name).body == BODY


def test_plugin_tools(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "skills design")
    root = cfg.paths.skills
    guide = write(
        root,
        "core/presentation-design",
        "# Brief\n\nStart here.\n\n## Fonts\n\nChoose two fonts.\n\n## Checks\n\n"
        + BODY,
        description="Грузи для презентации",
        tags=["презентация", "слайды"],
        requires=["design-direction"],
        tools=["design_brief"],
    )
    folder = guide.parent / "templates"
    folder.mkdir()
    (folder / "deck.html").write_text("<html></html>")
    write(root, "core/broken-one", description="Short", tools=["unknown_helper"])
    with closing(App(cfg)) as app:
        plugin = app.registry.plugins["skills"].instance
        loaded = plugin.skill_load("presentation-design")
        assert all(
            key in loaded
            for key in ("templates/deck.html", "design-direction", "skill_feedback")
        )
        section = plugin.skill_load("presentation-design", section="fonts")
        assert "Choose two fonts." in section and "Start here." not in section
        assert plugin.skill_search("Сделай презентацию").startswith(
            "presentation-design"
        )
        plugin.skill_feedback("presentation-design", True, "The brief helped")
        assert plugin.feedback()["presentation-design"]["helped"] == 1
        assert "1/1" in plugin.skill_stats()
        report = plugin.skill_check("broken-one")
        assert "unknown_helper" in report and "КОГДА" in report
        plugin.edit("presentation-design", BODY)
        assert plugin.find("presentation-design").stage == "tested"
        plugin.skill_update("presentation-design", BODY)
        assert plugin.find("presentation-design").stage == "draft"
        plugin.drop("presentation-design")
        assert any((root / ".trash").glob("presentation-design-*/templates/deck.html"))
        write(root, "core/brief-skill", tools=["design_brief"])
        plugin.library.invalidate()
        with (
            closing(app.agent(session_id="mine", scope="tg:1")) as mine,
            closing(app.agent(session_id="other", scope="tg:2")) as other,
        ):
            mine.active.discard("design_brief")
            other.active.discard("design_brief")
            scope = set_scope("tg:1")
            session = set_session("mine")
            try:
                plugin.skill_load("brief-skill")
            finally:
                reset_session(session)
                reset_scope(scope)
            assert "design_brief" in mine.active and "design_brief" not in other.active


def test_long_work_offers_a_skill(tmp_path, monkeypatch):
    with closing(App(prepare(tmp_path, monkeypatch, "skills"))) as app:

        def end(scope, calls):
            app.bus.emit_sync(
                "turn.end",
                session="one",
                scope=scope,
                turn=SimpleNamespace(tool_calls=calls, stopped=""),
            )

        def prompt(scope, session="one", role="admin"):
            return " ".join(
                app.bus.emit_sync(
                    "prompt.build",
                    scope=scope,
                    role=role,
                    session=session,
                    chunks=[],
                    drop=[],
                    tail=[],
                ).data["tail"]
            )

        end("tg:1", 18)
        assert "skill_write" not in prompt("tg:1", "two")
        assert "skill_write" in prompt("tg:1")
        assert "skill_write" not in prompt("tg:1")
        end("tg:1", 18)
        assert "skill_write" not in prompt("tg:1")
        end("tg:2", 18)
        assert "skill_write" not in prompt("tg:2", role="guest")
        end("tg:3", 3)
        assert "skill_write" not in prompt("tg:3")
