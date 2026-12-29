"""The HTML studio must retain each saved revision, even beyond the notes window."""

import base64
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from subprocess import CompletedProcess

import pytest

from modules.studio.design import studio
from modules.studio.design.docs import Docs
from modules.studio.design.plugin import DesignPlugin


def test_revisions_outlive_the_notes_window(tmp_path):
    folder = studio.create(tmp_path, "Портфолио")
    pages = [f"<html>{i}</html>" for i in range(1, 36)]
    numbers = [studio.save(folder, page, str(i)) for i, page in enumerate(pages, 1)]
    assert numbers == list(range(1, 36))
    assert [row["n"] for row in studio.meta_of(folder)["versions"]] == list(range(6, 36))
    for i, page in enumerate(pages, 1):
        assert (folder / f"v{i}.html").read_text(encoding="utf-8") == page
    assert (folder / "index.html").read_text(encoding="utf-8") == pages[-1]
    assert studio.projects(tmp_path)[0]["versions"] == 35


def test_interrupted_revision_is_not_overwritten(tmp_path):
    folder = studio.create(tmp_path, "Post")
    studio.save(folder, "first")
    (folder / "v2.html").write_text("unregistered", encoding="utf-8")
    assert studio.save(folder, "after restart") == 3
    assert (folder / "v2.html").read_text(encoding="utf-8") == "unregistered"
    assert (folder / "v3.html").read_text(encoding="utf-8") == "after restart"


def test_simultaneous_revisions_are_distinct(tmp_path):
    folder = studio.create(tmp_path, "Post")
    pages = [f"<html>{n}</html>" for n in range(16)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        numbers = list(pool.map(lambda page: studio.save(folder, page), pages))
    assert sorted(numbers) == list(range(1, 17))
    for n, page in zip(numbers, pages, strict=True):
        assert (folder / f"v{n}.html").read_text(encoding="utf-8") == page
    assert (folder / "index.html").read_text(encoding="utf-8") == pages[numbers.index(16)]


def test_failed_metadata_commit_keeps_previous_page(tmp_path, monkeypatch):
    folder = studio.create(tmp_path, "Post")
    studio.save(folder, "first")
    original = (folder / "meta.json").read_bytes()

    def fail(*args):
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(studio, "_write_meta", fail)
        with pytest.raises(OSError, match="disk full"):
            studio.save(folder, "second")
    assert (folder / "meta.json").read_bytes() == original
    assert (folder / "index.html").read_text(encoding="utf-8") == "first"
    number = studio.save(folder, "third")
    assert (folder / f"v{number}.html").read_text(encoding="utf-8") == "third"


def test_project_list_ignores_internal_directories_and_unusable_entries(tmp_path):
    project = studio.create(tmp_path, "Gallery")
    for name in ("docs", "runtime", "slides-eg"):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "data.txt").write_text("service")
    plug = DesignPlugin()
    plug.home = tmp_path
    assert [item["slug"] for item in plug.panel()["projects"]] == [project.name]
    assert plug.file_of("runtime", "data.txt") is None
    assert plug.file_of(project.name, "index.html") == project / "index.html"
    assert "нет проекта" in plug.design_save("docs", "<html>new</html>")
    assert not (tmp_path / "docs/index.html").exists()


@pytest.mark.parametrize("name", ["docs", "runtime", "trash"])
def test_new_html_project_does_not_claim_an_internal_directory(tmp_path, name):
    folder = studio.create(tmp_path, name)
    assert folder.name != name
    assert studio.projects(tmp_path)[0]["title"] == name


@pytest.mark.parametrize("bad", ["[", "null", "{}", '{"versions":[null]}',
                                 '{"versions":[{"n":1,"at":"bad"}]}'])
def test_broken_project_preserves_page_and_notes_and_does_not_hide_others(tmp_path, bad):
    other = studio.create(tmp_path, "Normal")
    folder = studio.create(tmp_path, "Incomplete")
    studio.save(folder, "previous")
    (folder / "meta.json").write_text(bad)
    assert [item["slug"] for item in studio.projects(tmp_path)] == [other.name]
    with pytest.raises(ValueError):
        studio.save(folder, "later")
    assert (folder / "index.html").read_text() == "previous"
    assert (folder / "v1.html").read_text() == "previous"
    assert (folder / "meta.json").read_text() == bad


def test_linked_project_or_page_does_not_redirect_edits(tmp_path):
    home = tmp_path / "design"
    project = studio.create(home, "Normal")
    archive = studio.create(tmp_path, "Archive")
    (home / "link").symlink_to(archive, target_is_directory=True)
    original = (archive / "index.html").read_bytes()
    (project / "index.html").rename(project / "saved.html")
    (project / "index.html").symlink_to(archive / "index.html")
    assert not studio.projects(home)
    with pytest.raises(ValueError):
        studio.project_dir(home, "link")
    with pytest.raises(ValueError):
        studio.save(project, "later")
    assert (archive / "index.html").read_bytes() == original


def test_commit_failure_after_page_replacement_keeps_last_registered_version(tmp_path, monkeypatch):
    folder = studio.create(tmp_path, "Post")
    studio.save(folder, "previous")
    path = type(folder)
    replace = path.replace

    def fail(self, dest):
        if dest == folder / "meta.json":
            raise OSError("metadata unavailable")
        return replace(self, dest)

    with monkeypatch.context() as patch:
        patch.setattr(path, "replace", fail)
        with pytest.raises(OSError, match="metadata unavailable"):
            studio.save(folder, "later")
    assert (folder / "index.html").read_text() == "previous"
    assert json.loads((folder / "meta.json").read_text())["versions"][-1]["n"] == 1
    assert studio.save(folder, "final") == 3


def test_saving_without_a_browser_invalidates_old_images(tmp_path, monkeypatch):
    folder = studio.create(tmp_path, "Gallery")
    (folder / "shot-desk.png").write_bytes(b"old preview")
    monkeypatch.setattr(studio.shutil, "which", lambda _: None)
    plugin = DesignPlugin()
    plugin.home = tmp_path
    report = plugin.design_save(folder.name, "<html>second</html>")
    assert "Firefox" in report
    assert not studio.projects(tmp_path)[0]["desk"]
    assert not (folder / "shot-desk.png").exists()
    assert "design_look" not in report


@pytest.mark.parametrize("case", ["exit", "truncated", "size", "later_save"])
def test_ignore_unconfirmed_browser_capture(tmp_path, monkeypatch, case):
    folder = studio.create(tmp_path, "Gallery")
    monkeypatch.setattr(studio.shutil, "which", lambda _: "firefox")
    shape = (2, 1) if case == "size" else (1, 1)
    monkeypatch.setattr(studio, "SIZES", {"desk": shape})

    def capture(args, **kwargs):
        out = Path(args[args.index("--screenshot") + 1])
        if case == "truncated":
            out.write_bytes(b"\x89PNG\r\n\x1a\n")
        else:
            out.write_bytes(base64.b64decode(
                "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGNgYGAAAAAEAAH2FzhVAAAAAElFTkSuQmCC"
            ))
        if case == "later_save":
            studio.save(folder, "<html>updated</html>")
        return CompletedProcess(args, 1 if case == "exit" else 0)

    monkeypatch.setattr(studio.subprocess, "run", capture)
    assert studio.render(folder) == {}
    assert not (folder / "shot-desk.png").exists()


def test_document_retention_only_prunes_registered_revisions(tmp_path):
    docs = Docs(tmp_path)
    doc = docs.new("Poster")
    history = docs.root / doc["id"] / "versions"
    history.mkdir()
    note = history / "000-my-backup.json"
    note.write_text("important")
    for n in range(34):
        doc = docs.save(dict(doc, title=f"Change {n}"), doc["updated"])
    assert note.read_text() == "important"
    assert [json.loads(file.read_text())["title"] for file in docs.versions(doc["id"])] == [
        f"Change {n}" for n in range(3, 33)
    ]


def test_pruning_failure_does_not_turn_a_committed_edit_into_a_conflict(tmp_path, monkeypatch):
    docs = Docs(tmp_path)
    doc = docs.new("Poster")
    for n in range(30):
        doc = docs.save(dict(doc, title=f"Change {n}"), doc["updated"])
    oldest = docs.versions(doc["id"])[0]
    unlink = Path.unlink

    def busy(path, *args, **kwargs):
        if path == oldest:
            raise PermissionError("in use")
        return unlink(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", busy)
        answer = docs.action({"action": "save", "doc": dict(doc, title="Saved"),
                              "expect": doc["updated"]})
    current = docs.get(doc["id"])
    assert current["title"] == "Saved"
    assert answer["saved"] and answer["updated"] == current["updated"]
    assert oldest.exists()
    docs.save(dict(current, title="Next"), current["updated"])
    assert not oldest.exists()
    assert len(docs.versions(doc["id"])) == 30


def test_document_list_survives_one_unreadable_revision(tmp_path):
    docs = Docs(tmp_path)
    good = docs.new("Poster")
    damaged = docs.new("Broken")
    path = docs.root / damaged["id"] / "doc.json"
    path.write_text(json.dumps(dict(damaged, updated=10**500)))
    assert [row["id"] for row in docs.list()] == [good["id"]]
