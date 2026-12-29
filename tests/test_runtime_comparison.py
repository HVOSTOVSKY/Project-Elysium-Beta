"""Check that an unchanged manifest cannot hide losses behind identical names."""

import json
from zipfile import ZipFile


def test_comparison_accounts_for_changes_and_relocation(tmp_path):
    from tools import compare_public

    source, live, target = (tmp_path / key for key in ("source", "live", "release"))
    catalog = tmp_path / "catalog"
    catalog.mkdir()
    for base in (source, live, target):
        folder = base / "plugins/example"
        folder.mkdir(parents=True)
        (folder / "plugin.toml").write_text('name="example"\nprovides=["service:demo"]')
        (folder / "view.js").write_text("private test detail")
        (folder / "plugin.py").write_text(
            'def a():\n    """old"""\n    return 1\n'
            "def b(n):return n + 1\ndef c():return 2\ndef drop():pass\n"
        )
    (live / "plugins/example/only.py").write_text("def local():return 42")
    path = target / "plugins/example"
    (path / "plugin.py").write_text("def a():return 1\ndef b(n):return n - 1")
    (path / "other.py").write_text("def c():return 2")
    (path / "plugin.toml").write_text('name="example"')
    with ZipFile(catalog / "example.zip", "w") as archive:
        for f in path.glob("*"):
            if f.name != "view.js":
                archive.write(f, "example/" + f.name)
    report = compare_public.runtime_delta(source, live, target, catalog)
    row = report["areas"]["example"]
    assert row["unchanged"] == row["changed"] == row["relocated"] == 1
    assert row["unmatched"] == 2 and row["installed_only"] == 1
    assert row["missing_providers"] == 1 and row["archive_gaps"] == 1
    assert "private test detail" not in json.dumps(report)


def test_nested_tests_and_moved_instruments(tmp_path):
    from tools.runtime_delta import runtime_delta

    source, live, target = (tmp_path / key for key in ("source", "live", "release"))
    for parent in (source, target):
        folder = parent / "plugins/music"
        folder.mkdir(parents=True)
        (folder / "plugin.toml").write_text('name="music"')
    dev = source / "plugins/music"
    (dev / "tests").mkdir()
    (dev / "tests/test_old.py").write_text("def test_example():pass")
    (dev / "instruments").mkdir()
    (dev / "instruments/one.dsp").write_text("// note\nprocess = _;")
    (dev / "instruments/two.dsp").write_text("process = _;")
    (target / "plugins/music/one.dsp").write_text("process = _;")
    (target / "plugins/music/two.dsp").write_text("process = 0;")
    areas = runtime_delta(source, live, target)["areas"]
    assert areas["music"]["reference"] == 0
    assert areas["music"]["missing_files"] == 0
    assert areas["music"]["moved_files"] == 2
    assert areas["music"]["changed_files"] == 1
    assert areas["music"]["extra_files"] == 0
    assert areas["music.tests"]["unmatched"] == 1


def test_campaign_key_classification_preserves_all_direct_differences(tmp_path):
    from tools import compare_public

    roots = [tmp_path / name for name in ("source", "installed", "public")]
    for i, root in enumerate(roots):
        folder = root / "plugins/gm"
        folder.mkdir(parents=True)
        (folder / "plugin.toml").write_text('name="gm"')
        args = {
            "sheet": ("", "", "campaign"),
            "traits": ("who, level=1", "who, rank=1", "campaign, who, level=1"),
            "mode": ("which", "which", "campaign, which=''"),
            "title": ("label", "label", "label, campaign"),
            "create": ("player, name", "player, name", "campaign, player, name"),
            "roll": ("dice", "dice", "dice"),
        }
        (folder / "api.py").write_text("".join(
            f"@tool('test')\ndef gm_{key}({forms[i]}): pass\n"
            for key, forms in args.items()
        ))
    report = compare_public.compare(*roots)["plugins"]["gm"]
    assert report["changed_arguments_count"] == 5
    assert report["campaign_argument_only"] == ["tool:gm_create", "tool:gm_sheet"]
    assert report["other_argument_changes"] == ["tool:gm_mode", "tool:gm_title", "tool:gm_traits"]
    assert sorted(report["campaign_argument_only"] + report["other_argument_changes"]) == report["changed_arguments"]


def test_skill_review_distinguishes_translations_from_stale_content(tmp_path):
    from tools import compare_public

    source, live, public = (tmp_path / key for key in ("source", "live", "release"))
    for root in (source, live, public):
        folder = root / "bundled_skills/demo"
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text("translated" if root == public else "source text")
        (folder / "example.txt").write_text("fixture")
        plugin = root / ("modules/agent/skills" if root == public else "plugins/skills")
        plugin.mkdir(parents=True)
        (plugin / "suggest.py").write_text("version = 1")
    previous = compare_public.skill_snapshot(source, live, public)
    assert not compare_public.skill_review(previous, previous)
    for root in (source, live):
        (root / "bundled_skills/demo/SKILL.md").write_text("new original")
        (root / "plugins/skills/suggest.py").write_text("version = 2")
    (live / "bundled_skills/demo/example.txt").write_text("installed revision")
    (public / "bundled_skills/demo/SKILL.md").write_text("new translation")
    (source / "bundled_skills/demo/_retired").mkdir()
    (source / "bundled_skills/demo/_retired/old").write_text("unused")
    (live / "bundled_skills/demo/link").symlink_to(source / "bundled_skills/demo/example.txt")
    current = compare_public.skill_snapshot(source, live, public)
    assert len(current) == 3 and "installed revision" not in json.dumps(current)
    assert compare_public.skill_review(previous, current) == {
        "bundled_skills/demo/SKILL.md": "changed_together",
        "bundled_skills/demo/example.txt": "source_install_differ",
        "plugins/skills/suggest.py": "public_unchanged",
    }
    (public / "modules/agent/skills/suggest.py").unlink()
    changes = compare_public.skill_review(current, compare_public.skill_snapshot(source, live, public))
    assert changes["plugins/skills/suggest.py"] == "missing_public"


def test_skill_contracts_check_the_guides_even_without_a_baseline(tmp_path):
    from tools import compare_public

    source, live, public = (tmp_path / key for key in ("source", "installed", "release"))
    template = """---
name: demo
description: Example
stage: draft
requires: first
tags: private trigger
tools: sample
---
Private instructions"""
    for root in (source, live, public):
        folder = root / "bundled_skills/demo"
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text(template, encoding="utf8")
    guide = public / "bundled_skills/demo/SKILL.md"
    translated = template.replace("private trigger", "example").replace("Private instructions", "Example text")
    guide.write_text(translated, encoding="utf8")
    (public / "locales").mkdir()
    (public / "locales/ru.toml").write_text('[skill_terms]\ndemo = "Private trigger, other"')
    assert compare_public.skill_contracts(source, live, public) == {"checked": 1, "issues": {}}
    guide.write_text(translated.replace("draft", "tested").replace("sample", "other")
                     .replace("first", "second").replace("Example text", ""), encoding="utf8")
    (live / "bundled_skills/demo/SKILL.md").write_text(template.replace("trigger", "term"))
    report = compare_public.skill_contracts(source, live, public)
    assert report == {"checked": 1, "issues": {"demo": ["body", "requires", "stage", "tags", "tools"]}}
    assert "private" not in json.dumps(report).lower()
    guide.unlink()
    assert compare_public.skill_contracts(source, live, public)["issues"] == {"demo": ["missing_public"]}


def test_skill_review_requires_body_update_when_only_translation_header_changes(tmp_path):
    from tools import compare_public

    source, live, public = (tmp_path / key for key in ("source", "live", "release"))
    key = "bundled_skills/demo/SKILL.md"

    def write(root, revision, body):
        guide = root / key
        guide.parent.mkdir(parents=True, exist_ok=True)
        guide.write_text(f"---\nname: demo\nupdated: {revision}\n---\n{body}\n", encoding="utf8")

    for root in (source, live):
        write(root, 1, "Original guide")
    write(public, 1, "Translated text")
    old = compare_public.skill_snapshot(source, live, public)
    legacy = {key: {side: old[key][side] for side in ("source", "installed", "public")}}
    assert not compare_public.skill_review(legacy, old)
    assert not compare_public.skill_review(old, legacy)
    for root in (source, live):
        write(root, 2, "New private example")
    write(public, 2, "\r\nTranslated text   \r\n")
    current = compare_public.skill_snapshot(source, live, public)
    assert compare_public.skill_review(old, current) == {key: "public_body_unchanged"}
    assert "private" not in str(current)
    write(public, 2, "Translated text and new example")
    translated = compare_public.skill_snapshot(source, live, public)
    assert compare_public.skill_review(old, translated) == {key: "changed_together"}
    for root in (source, live):
        write(root, 3, "New private example")
    write(public, 3, "Translated text and new example")
    metadata = compare_public.skill_snapshot(source, live, public)
    assert compare_public.skill_review(translated, metadata) == {key: "changed_together"}
