"""Check navigation and inventory across all four public guides."""

import re
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
LANGS = ("", ".ru", ".ja", ".zh")


@pytest.mark.parametrize("suffix", LANGS)
def test_documentation_links(suffix):
    for stem in (
        "README",
        "docs/guide",
        "docs/skills",
        "docs/modules",
        "docs/operations",
        "docs/branding/README",
    ):
        path = ROOT / f"{stem}{suffix}.md"
        text = path.read_text(encoding="utf-8")
        for language in LANGS:
            assert f"{Path(stem).name}{language}.md" in text, path
        for target in re.findall(r'(?:\]\(|(?:href|src)=")([^)"\s]+)', text):
            if target.startswith("https://"):
                continue
            url, _, anchor = target.partition("#")
            dest = (path.parent / url).resolve() if url else path
            assert dest.is_relative_to(ROOT) and dest.exists(), (path, target)
            if anchor:
                assert f'name="{anchor}"' in dest.read_text(encoding="utf-8"), (
                    path,
                    target,
                )


@pytest.mark.parametrize("suffix", LANGS)
def test_documented_inventories(suffix):
    skills = (DOCS / f"skills{suffix}.md").read_text(encoding="utf-8")
    links = re.findall(r"\.\./bundled_skills/([^/]+)/SKILL\.md", skills)
    assert sorted(links) == sorted(
        p.parent.name for p in (ROOT / "bundled_skills").glob("*/SKILL.md")
    )
    modules = (DOCS / f"modules{suffix}.md").read_text(encoding="utf-8")
    graph = tomllib.loads(
        (ROOT / "distribution/modules.toml").read_text(encoding="utf-8")
    )
    assert set(re.findall(r"^\| `([\w-]+)` \|", modules, re.M)) == set(graph["modules"])
    guide = (DOCS / f"guide{suffix}.md").read_text(encoding="utf-8")
    for bank in (ROOT / "desktop/app/src/daw/forge/flux").glob("*.tsv"):
        count = len(bank.read_text(encoding="utf-8").splitlines())
        assert re.search(rf"/{re.escape(bank.name)}\) \| [^|]+ \| {count} \|", guide)
