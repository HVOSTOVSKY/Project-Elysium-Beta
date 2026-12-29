"""Preserve active skills and their versions when a sync fails."""

from pathlib import Path

import pytest

from modules.agent.skills import library
from modules.agent.skills.library import Library, sync_bundled


def skill(root: Path, name: str, body: str = "old") -> Path:
    p = root / name / "SKILL.md"
    p.parent.mkdir(exist_ok=True, parents=True)
    p.write_text(f"---\nname: {name}\ndescription: sample\n---\n\n{body}\n")
    return p


def fail(*args, **kwargs):
    raise OSError("mock copy error")


def test_backup_failure_preserves_edit(tmp_path, monkeypatch):
    path = skill(tmp_path, "alpha")
    lib = Library(tmp_path)
    original = path.read_bytes()
    monkeypatch.setattr(library.shutil, "copy2", fail)
    with pytest.raises(OSError):
        lib.write(lib.find("alpha"), body="lost")
    assert path.read_bytes() == original and not lib.history("alpha")


def test_sync_copies_all_before_replacing_first(tmp_path, monkeypatch):
    source, dest = tmp_path / "source", tmp_path / "skills"
    for name in ["alpha", "beta"]:
        skill(source, name, "new")
        skill(dest / "core", name)
    copytree = library.shutil.copytree

    def copy(src, *args, **kwargs):
        if Path(src).name == "beta":
            fail()
        return copytree(src, *args, **kwargs)

    monkeypatch.setattr(library.shutil, "copytree", copy)
    with pytest.raises(OSError):
        sync_bundled(source, dest)
    for name in ["alpha", "beta"]:
        assert Library(dest).find(name).body.strip() == "old"


def test_sync_history_order_and_duplicate_rollback(tmp_path, monkeypatch):
    source, dest = tmp_path / "source", tmp_path / "skills"
    monkeypatch.setattr(library.time, "strftime", lambda *a: "20000101-000000")
    for idx in range(4):
        skill(source, "alpha", str(idx))
        assert sync_bundled(source, dest) == 1
    lib = Library(dest)
    versions = lib.history("alpha")
    assert [v.read_text().strip()[-1] for v in versions] == ["2", "1", "0"]
    lib.rollback("alpha", versions[-1].stem)
    assert lib.find("alpha").body.strip() == "0"


def test_sync_rejects_symlink_in_skill(tmp_path):
    source, dest = tmp_path / "source", tmp_path / "skills"
    path = skill(source, "alpha")
    (path.parent / "outside").symlink_to(path)
    with pytest.raises(ValueError):
        sync_bundled(source, dest)
    assert not (dest / "core" / "alpha").exists()


def test_create_and_history_do_not_escape_library(tmp_path):
    lib = Library(tmp_path / "skills")
    with pytest.raises(ValueError):
        lib.create("../outside", {}, "bad", where="")
    with pytest.raises(ValueError):
        lib.history("../../outside")
    assert not (tmp_path / "outside").exists()


def test_write_stale_skill_does_not_replace_newer_version(tmp_path):
    path = skill(tmp_path, "alpha")
    lib = Library(tmp_path)
    original = lib.find("alpha")
    lib.write(original, body="first")
    with pytest.raises(ValueError):
        lib.write(original, body="second")
    assert path.read_text().strip().endswith("first")


def test_sync_rollback_includes_previous_directories(tmp_path, monkeypatch):
    source, dest = tmp_path / "source", tmp_path / "skills"
    for name in ["alpha", "beta"]:
        skill(source, name, "new")
        old = skill(dest / "core", name)
        (old.parent / "extra.txt").write_text(name)
    original = Path.rename

    def rename(self, target):
        if self.parent.name.startswith(".sync-") and self.name == "beta":
            fail()
        return original(self, target)

    monkeypatch.setattr(Path, "rename", rename)
    with pytest.raises(OSError):
        sync_bundled(source, dest)
    for name in ["alpha", "beta"]:
        current = Library(dest).find(name)
        assert current.body.strip() == "old"
        assert (current.folder / "extra.txt").read_text() == name


def test_identical_bundle_keeps_version_and_does_not_grow_history(tmp_path):
    source, dest = tmp_path / "source", tmp_path / "skills"
    skill(source, "alpha")
    assert sync_bundled(source, dest) == 1
    lib = Library(dest)
    stamp = lib.find("alpha").path.stat().st_ino
    assert sync_bundled(source, dest) == 1
    assert not lib.history("alpha")
    assert lib.find("alpha").path.stat().st_ino == stamp


def test_multi_file_guide_upgrade_requires_an_unmodified_tree(tmp_path):
    import hashlib

    source, dest = tmp_path / "source", tmp_path / "profile"
    guide = skill(source, "deck", "old")
    example = guide.parent / "template.html"
    example.write_text("original")
    sync_bundled(source, dest)
    installed = dest / "core/deck"
    previous = {"deck": {hashlib.sha256(guide.read_bytes()).hexdigest()}}
    guide.write_text(guide.read_text().replace("old", "new"))

    def refresh():
        sync_bundled(source, dest, missing_only=True, previous_guides=previous)
        return (installed / "SKILL.md").read_text().strip().splitlines()[-1]

    local = installed / "template.html"
    local.write_text("custom")
    assert refresh() == "old" and local.read_text() == "custom"
    local.unlink()
    assert refresh() == "old" and not local.exists()
    local.symlink_to(example)
    assert refresh() == "old" and local.is_symlink()
    local.unlink()
    local.write_text("original")
    assert refresh() == "new"
    assert refresh() == "new"
    assert [
        p.read_text().strip().splitlines()[-1] for p in Library(dest).history("deck")
    ] == ["old"]


def test_only_the_known_support_file_can_be_replaced(tmp_path, monkeypatch):
    import hashlib

    source, dest = tmp_path / "bundle", tmp_path / "profile"
    guide = skill(source, "deck")
    checker = guide.parent / "tools" / "check.mjs"
    checker.parent.mkdir()
    checker.write_bytes(b"old script\n")
    versions = {"deck": {hashlib.sha256(guide.read_bytes()).hexdigest()}}
    known = {"deck/tools/check.mjs": {hashlib.sha256(checker.read_bytes()).hexdigest()}}
    monkeypatch.setattr(library, "PREVIOUS_FILES", known, raising=False)
    sync_bundled(source, dest)
    guide.write_text(guide.read_text().replace("old", "new"))
    checker.write_bytes(b"new script\n")
    local = dest / "core/deck/tools/check.mjs"

    def refresh():
        sync_bundled(source, dest, missing_only=True, previous_guides=versions)
        return local.read_bytes()

    local.write_bytes(b"my notes\n")
    assert refresh() == b"my notes\n"
    local.write_bytes(b"old script\n")
    extra = local.with_name("own.txt")
    extra.write_bytes(b"old script\n")
    assert refresh() == b"old script\n"
    extra.unlink()
    assert refresh() == b"new script\n"
    assert refresh() == b"new script\n"
    (old,) = Library(dest).history("deck")
    assert (
        old.with_suffix(".bundle") / "tools/check.mjs"
    ).read_bytes() == b"old script\n"


def test_migrate_historical_directory_only_if_every_entry_is_stock(tmp_path, monkeypatch):
    import hashlib

    source, dest = tmp_path / "source", tmp_path / "profile"
    guide = skill(source, "deck", "original")
    folder = guide.parent / "templates"
    folder.mkdir()
    (folder / "example.txt").write_bytes(b"old stock")
    sync_bundled(source, dest)
    old = guide.read_bytes()
    revision = hashlib.sha256(old).hexdigest()
    digest = hashlib.sha256()
    for path, value in [
        ("SKILL.md", revision),
        ("templates", "directory"),
        ("templates/example.txt", hashlib.sha256(b"old stock").hexdigest()),
    ]:
        digest.update(path.encode() + b"\0" + value.encode() + b"\0")
    monkeypatch.setattr(
        library, "PREVIOUS_BUNDLES", {("deck", revision): {digest.hexdigest()}}, raising=False
    )
    guide.write_text(guide.read_text().replace("original", "replacement"))
    (folder / "example.txt").unlink()
    (folder / "checker.txt").write_text("new")
    target = dest / "core/deck"
    local = target / "templates/example.txt"

    def upgrade():
        sync_bundled(source, dest, missing_only=True, previous_guides={"deck": {revision}})
        return (target / "SKILL.md").read_bytes()

    local.write_bytes(b"own notes")
    assert upgrade() == old and local.read_bytes() == b"own notes"
    local.unlink()
    assert upgrade() == old and not local.exists()
    local.symlink_to(guide)
    assert upgrade() == old and local.is_symlink()
    local.unlink()
    local.write_bytes(b"old stock")
    extra = target / "draft"
    extra.mkdir()
    assert upgrade() == old and extra.exists()
    extra.rmdir()
    assert upgrade() == guide.read_bytes() and not local.exists()
    assert upgrade() == guide.read_bytes()
    (saved,) = Library(dest).history("deck")
    assert saved.read_bytes() == old
    assert (saved.with_suffix(".bundle") / "templates/example.txt").read_bytes() == b"old stock"


def test_bundle_upgrade_keeps_user_edits_and_unknown_versions(tmp_path):
    src, root, baseline = (tmp_path / n for n in ("src", "skills", "baseline"))
    for name in ("clean", "edited", "attachment", "unknown", "language"):
        skill(src, name, "new")
        skill(root / "core", name)
        if name != "unknown":
            skill(baseline, name)
    skill(src, "added", "new")
    core = root / "core"
    edited = skill(core, "edited", "my changes")
    (core / "attachment" / "notes").write_text("mine")
    sync_bundled(src, root, previous=baseline, exclude={"language"})
    for name in ("clean", "added"):
        assert (core / name / "SKILL.md").read_bytes() == (src / name / "SKILL.md").read_bytes()
    assert "my changes" in edited.read_text()
    assert (core / "attachment" / "notes").read_text() == "mine"
    for name in ("attachment", "unknown", "language"):
        assert (core / name / "SKILL.md").read_text().endswith("old\n")
    sync_bundled(baseline, root, previous=src)
    assert "my changes" in edited.read_text()
    assert (core / "clean" / "SKILL.md").read_text().endswith("old\n")


def test_missing_or_linked_baseline_cannot_authorize_replacement(tmp_path):
    src, root, old = (tmp_path / n for n in ("src", "skills", "old"))
    skill(src, "sample", "new")
    active = skill(root / "core", "sample", "mine")
    sync_bundled(src, root, previous=old)
    assert active.read_text().endswith("mine\n")
    old.symlink_to(root / "core", target_is_directory=True)
    sync_bundled(src, root, previous=old)
    assert active.read_text().endswith("mine\n")
